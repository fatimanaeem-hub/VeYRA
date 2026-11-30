"""
Per-gateway DAG replicas (Phase 3b).

In Phase 3a every gateway appended to one shared DagLedger object, so a new
transaction was visible to all gateways at the instant it was created and
the t signatures of a finality certificate were produced in one place. That
is the paper's logical model, but not how a deployed network behaves.

Here each gateway keeps its own replica of BC_Data:

  * A gateway publishes into its own replica (Alg. 4 against its own view).
  * The transaction is gossiped to the other gateways over the backhaul.
    Each receiver re-checks it (header hash, Merkle root, PoPQW, parents
    present) before adding it. A transaction whose parents have not arrived
    yet waits in an orphan buffer until they do.
  * Approvals are counted per replica. When a transaction reaches FT in a
    gateway's own replica, that gateway signs a share of the certificate
    (one ML-DSA-44 signature) and sends it to the transaction's origin.
  * The origin finalises once it holds t valid shares, then broadcasts the
    certificate (FINAL); each receiver verifies the t signatures before
    marking the transaction final in its replica.

Payloads stay in the service process, exactly as for the radio in Phase 3a:
OMNeT++ carries packets of the real size over simulated links, and the
service applies each message when OMNeT++ says it has arrived.
"""

from __future__ import annotations

import dataclasses

from . import clock, crypto
from .ledger import DagLedger, Transaction, check_popqw, merkle_root

# Bytes on the backhaul (payload only; the link adds its own header).
SIG_BYTES = 2420            # one ML-DSA-44 signature
HASH_BYTES = 32


def tx_wire_bytes(tx: Transaction) -> int:
    """Size of a transaction as gossiped: Eq. 10 fields + C_j."""
    return (len(tx.ciphertext) + len(tx.gateway_id) + 8          # C_j, gid, tso
            + 2 * HASH_BYTES + HASH_BYTES + HASH_BYTES           # parents, H_pb, MR
            + 8 + 1 + HASH_BYTES                                 # N, D, H(Tx)
            + len(tx.tx_id))


def share_wire_bytes() -> int:
    return SIG_BYTES + HASH_BYTES + 8                            # sig, H(Tx), signer


def final_wire_bytes(t: int) -> int:
    return t * (SIG_BYTES + 8) + HASH_BYTES


class ReplicaLedger(DagLedger):
    """One gateway's copy of BC_Data."""

    def __init__(self, gid: str, network_nodes: int, difficulty_bits: int = 12,
                 threshold_t: int = 3):
        self.gid = gid
        super().__init__(network_nodes, difficulty_bits, threshold_t)
        self.orphans: dict[str, tuple[Transaction, float]] = {}  # tx_id -> (tx, since)
        self.arrived_at: dict[str, float] = {}                   # tx_id -> sim time added
        self.signed: set[str] = set()          # tx_ids this gateway has signed a share for
        self.final_waiting: dict[str, list] = {}  # FINAL received before the tx itself
        self.stale_parent_refs = 0             # received tx approves one we already finalised
        self.orphan_waits: list[float] = []
        self.received = 0
        self.receive_rejected: list[dict] = []

    # Transaction ids must be unique across replicas: TX-<gw>-<n>.
    def next_id(self, gateway_id: str) -> str:
        with self.lock:
            self._counter += 1
            return f"TX-{gateway_id[-2:]}-{self._counter:05d}"

    def append(self, tx: Transaction) -> dict:
        res = super().append(tx)
        if res["accepted"]:
            self.arrived_at[tx.tx_id] = clock.now()
        return res

    # ---- gossip in --------------------------------------------------------
    @staticmethod
    def copy_of(tx: Transaction) -> Transaction:
        """A replica's own copy: same Eq. 10 fields, fresh per-replica state."""
        return dataclasses.replace(tx, references=0, weight=0, finalized=False,
                                   finalized_at=None, tpq_sig=[])

    def structurally_valid(self, tx: Transaction) -> tuple[bool, str]:
        if tx.tx_hash != tx.header():
            return False, "transaction hash does not match its header"
        if merkle_root([*tx.parents, tx.tx_hash]) != tx.merkle_root:
            return False, "Merkle root mismatch"
        if not check_popqw(tx.tx_hash, tx.gateway_id, tx.popqw_nonce, tx.popqw_difficulty):
            return False, "PoPQW invalid"
        return True, "ok"

    def receive(self, src: Transaction) -> dict:
        """Apply a gossiped transaction. Returns what happened, including any
        orphans that could be added because this one arrived."""
        if src.tx_id in self.txs or src.tx_id in self.orphans:
            return {"status": "duplicate", "added": []}
        tx = self.copy_of(src)
        ok, why = self.structurally_valid(tx)
        if not ok:
            self.receive_rejected.append({"tx_id": tx.tx_id, "reason": why, "at": clock.now()})
            return {"status": "rejected", "reason": why, "added": []}
        if any(p not in self.txs for p in tx.parents):
            self.orphans[tx.tx_id] = (tx, clock.now())
            return {"status": "orphan", "added": []}
        added = [self._insert(tx)]
        added += self._drain_orphans()
        return {"status": "added", "added": added}

    def _insert(self, tx: Transaction) -> str:
        """Add a verified received transaction to this replica.

        The creator chose its parents from its own view. A parent may already
        be final here (our replica saw more approvals sooner); the creator could
        not know that, so the reference is accepted and counted, not rejected.
        """
        with self.lock:
            for p in set(tx.parents):
                if self.txs[p].finalized:
                    self.stale_parent_refs += 1
            self.txs[tx.tx_id] = tx
            self.order.append(tx.tx_id)
            self._pending.add(tx.tx_id)
            for p in set(tx.parents):
                self.txs[p].references += 1
            self._credit_approvals(tx)
            self.arrived_at[tx.tx_id] = clock.now()
            self.received += 1
        waiting = self.final_waiting.pop(tx.tx_id, None)
        if waiting is not None:
            self.mark_final(tx.tx_id, waiting)
        return tx.tx_id

    def _drain_orphans(self) -> list[str]:
        added = []
        progress = True
        while progress:
            progress = False
            for tid, (tx, since) in list(self.orphans.items()):
                if all(p in self.txs for p in tx.parents):
                    del self.orphans[tid]
                    self.orphan_waits.append(clock.now() - since)
                    added.append(self._insert(tx))
                    progress = True
        return added

    # ---- finality ---------------------------------------------------------
    def ready_to_sign(self) -> list[Transaction]:
        """Transactions that reached FT in this replica and that this gateway
        has not signed yet (and that are not already final)."""
        with self.lock:
            return [self.txs[i] for i in sorted(self._pending)
                    if i not in self.signed and not self.txs[i].finalized
                    and self.txs[i].weight >= self.FT]

    def mark_final(self, tx_id: str, certificate: list[dict]) -> bool:
        tx = self.txs.get(tx_id)
        if tx is None:
            self.final_waiting[tx_id] = certificate
            return False
        if tx.finalized:
            return False
        with self.lock:
            tx.tpq_sig = certificate
            tx.finalized = True
            tx.finalized_at = clock.now()
            self._pending.discard(tx_id)
        return True

    def finalize_ready(self, gateways: list) -> list[Transaction]:   # pragma: no cover
        raise RuntimeError("replicas finalise through signature shares, not finalize_ready")


def sign_share(gateway, tx: Transaction) -> dict:
    sig = crypto.sign(gateway.sig_key.secret, bytes.fromhex(tx.tx_hash))
    return {"gateway_id": gateway.gid, "sig": sig, "bytes": len(sig)}


def verify_share(gateway, tx_hash: str, share: dict) -> bool:
    return crypto.verify(gateway.sig_key.public, bytes.fromhex(tx_hash), share["sig"])
