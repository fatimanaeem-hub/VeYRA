//
// VEYRA Phase 3b - wired backhaul port. See VeyraBackhaulPort.h.
//

#include "veyra/VeyraBackhaulPort.h"

#include <algorithm>

#include "veyra/VeyraRsuApp.h"

using namespace omnetpp;

namespace veyra {

Define_Module(VeyraBackhaulPort);

std::FILE* VeyraBackhaulPort::csv = nullptr;
int VeyraBackhaulPort::openPorts = 0;

enum BackhaulTimerKind {
    DRAIN_TIMER = 400,
    RTO_TIMER = 401
};

static int nodeIndexOf(cModule* node)
{
    return node->isVector() ? node->getIndex() : -1;
}

VeyraBackhaulPort::~VeyraBackhaulPort()
{
    for (auto& l : links) {
        for (auto* p : l.queue) delete p;
        cancelAndDelete(l.drainTimer);
    }
    for (auto& kv : unacked) {
        delete kv.second.copy;
        cancelAndDelete(kv.second.timer);
    }
}

void VeyraBackhaulPort::initialize(int stage)
{
    if (stage == 0) {
        if (openPorts == 0 && csv) { // new run in the same process
            std::fclose(csv);
            csv = nullptr;
        }
        openPorts++;
        self = nodeIndexOf(getParentModule());
        nodeName = getParentModule()->getFullName();
        headerBytes = par("headerBytes");
        ackBytes = par("ackBytes");
        rtoMin = par("rtoMin");
        maxAttempts = par("maxAttempts");
        oneWayDelaySignal = registerSignal("backhaulDelay");
    }
    else if (stage == 1) {
        int n = gateSize("port");
        links.resize(n);
        for (int i = 0; i < n; i++) {
            cGate* out = gate("port$o", i);
            cGate* end = out->getPathEndGate();
            if (!end || end == out) throw cRuntimeError("%s: backhaul port %d is not connected", nodeName.c_str(), i);
            int peer = nodeIndexOf(end->getOwnerModule()->getParentModule());
            links[i].peer = peer;
            gateOf[peer] = i;
            links[i].drainTimer = new cMessage("drain", DRAIN_TIMER);
            links[i].drainTimer->setContextPointer(&links[i]);

            // Retransmission timeout: three round trips of a full-size
            // packet, never below rtoMin.
            double rtt = 0;
            if (auto* ch = dynamic_cast<cDatarateChannel*>(out->getTransmissionChannel())) {
                double rate = ch->getDatarate();
                double txTime = rate > 0 ? (8.0 * (headerBytes + 8000)) / rate : 0;
                rtt = 2 * (ch->getDelay().dbl() + txTime);
            }
            links[i].rto = std::max(rtoMin, SimTime(3 * rtt));
        }
    }
}

BackhaulUser* VeyraBackhaulPort::user()
{
    cModule* appl = getParentModule()->getSubmodule("appl");
    auto* u = dynamic_cast<BackhaulUser*>(appl);
    if (!u) throw cRuntimeError("%s: its 'appl' cannot take backhaul packets", nodeName.c_str());
    return u;
}

bool VeyraBackhaulPort::sendTo(int dst, const std::string& kind, const std::string& txId, long payloadBytes)
{
    Enter_Method("sendTo(%d, %s)", dst, kind.c_str());
    auto it = gateOf.find(dst);
    if (it == gateOf.end()) return false;
    int g = it->second;
    Link& l = links[g];

    auto* p = new VeyraBackhaulPkt(kind.c_str());
    p->setTxId(txId.c_str());
    p->setSrcRsu(self);
    p->setDstRsu(dst);
    p->setSeq(l.nextSeq++);
    p->setPayloadBytes(payloadBytes);
    p->setByteLength(payloadBytes + headerBytes);
    p->setFirstSentAt(simTime());
    l.packetsSent++;

    Unacked u;
    u.copy = p->dup();
    u.rto = l.rto;
    u.timer = new cMessage("rto", RTO_TIMER);
    auto key = std::make_pair(dst, p->getSeq());
    unacked[key] = u;
    timerKey[u.timer] = key;
    scheduleAt(simTime() + u.rto, u.timer);

    enqueue(g, p);
    return true;
}

void VeyraBackhaulPort::enqueue(int gateIdx, VeyraBackhaulPkt* pkt)
{
    links[gateIdx].queue.push_back(pkt);
    drain(gateIdx);
}

void VeyraBackhaulPort::drain(int gateIdx)
{
    Link& l = links[gateIdx];
    cGate* out = gate("port$o", gateIdx);
    cChannel* ch = out->getTransmissionChannel();
    while (!l.queue.empty()) {
        if (ch->isBusy()) {
            // The link is still serialising the previous packet.
            if (!l.drainTimer->isScheduled()) scheduleAt(ch->getTransmissionFinishTime(), l.drainTimer);
            return;
        }
        VeyraBackhaulPkt* p = l.queue.front();
        l.queue.pop_front();
        l.bytesSent += p->getByteLength();
        send(p, out);
    }
}

void VeyraBackhaulPort::handleMessage(cMessage* msg)
{
    if (msg->isSelfMessage()) {
        if (msg->getKind() == DRAIN_TIMER) {
            Link* l = static_cast<Link*>(msg->getContextPointer());
            drain(static_cast<int>(l - links.data()));
        }
        else if (msg->getKind() == RTO_TIMER) {
            onTimeout(msg);
        }
        return;
    }
    auto* pkt = check_and_cast<VeyraBackhaulPkt*>(msg);
    onArrival(pkt, msg->getArrivalGate()->getIndex());
}

void VeyraBackhaulPort::onTimeout(cMessage* timer)
{
    auto kit = timerKey.find(timer);
    if (kit == timerKey.end()) {
        delete timer;
        return;
    }
    auto key = kit->second;
    Unacked& u = unacked[key];
    int g = gateOf[key.first];
    Link& l = links[g];
    if (u.copy->getAttempt() >= maxAttempts) {
        l.gaveUp++;
        csvRow(u.copy, "gave_up");
        EV_WARN << nodeName << ": gave up on " << u.copy->getName() << " " << u.copy->getTxId() << " to node "
                << key.first << " after " << maxAttempts << " attempts" << endl;
        delete u.copy;
        timerKey.erase(timer);
        delete timer;
        unacked.erase(key);
        return;
    }
    u.copy->setAttempt(u.copy->getAttempt() + 1);
    l.retransmissions++;
    enqueue(g, u.copy->dup());
    u.rto = u.rto * 2;
    scheduleAt(simTime() + u.rto, timer);
}

void VeyraBackhaulPort::onArrival(VeyraBackhaulPkt* pkt, int gateIdx)
{
    Link& l = links[gateIdx];
    if (pkt->hasBitError()) {
        // Corrupted on the link: dropped, no acknowledgement, the sender
        // retransmits after its timeout.
        l.lostOnArrival++;
        csvRow(pkt, "lost");
        delete pkt;
        return;
    }
    if (pkt->isAck()) {
        auto key = std::make_pair(pkt->getSrcRsu(), pkt->getSeq());
        auto it = unacked.find(key);
        if (it != unacked.end()) {
            cancelEvent(it->second.timer);
            timerKey.erase(it->second.timer);
            delete it->second.timer;
            delete it->second.copy;
            unacked.erase(it);
        }
        delete pkt;
        return;
    }

    // Acknowledge every data packet (also duplicates: the first ACK may have been lost).
    auto* ack = new VeyraBackhaulPkt("ACK");
    ack->setIsAck(true);
    ack->setSrcRsu(self);
    ack->setDstRsu(pkt->getSrcRsu());
    ack->setSeq(pkt->getSeq());
    ack->setByteLength(ackBytes);
    l.acksSent++;
    enqueue(gateIdx, ack);

    auto key = std::make_pair(pkt->getSrcRsu(), pkt->getSeq());
    if (delivered.count(key)) {
        csvRow(pkt, "duplicate"); // a retransmission whose original got through
        delete pkt;
        return;
    }
    delivered.insert(key);
    emit(oneWayDelaySignal, simTime() - pkt->getFirstSentAt());
    csvRow(pkt, "delivered");
    user()->onBackhaul(pkt);
}

void VeyraBackhaulPort::csvRow(const VeyraBackhaulPkt* pkt, const char* event)
{
    if (!csv) {
        const std::string& dir = VeyraRsuApp::resultsRunDir();
        if (dir.empty()) return;
        csv = std::fopen((dir + "/backhaul.csv").c_str(), "w");
        if (!csv) return;
        std::fputs("sim_s,event,kind,tx,from,to,seq,attempt,payload_bytes,bytes,first_sent_s,delay_ms\n", csv);
    }
    std::fprintf(csv, "%.6f,%s,%s,%s,%d,%d,%ld,%d,%ld,%ld,%.6f,%.3f\n", simTime().dbl(), event, pkt->getName(),
            pkt->getTxId(), pkt->getSrcRsu(), pkt->getDstRsu(), pkt->getSeq(), pkt->getAttempt(), pkt->getPayloadBytes(),
            (long) pkt->getByteLength(), pkt->getFirstSentAt().dbl(), (simTime() - pkt->getFirstSentAt()).dbl() * 1000.0);
}

void VeyraBackhaulPort::finish()
{
    for (auto& l : links) {
        std::string to = l.peer < 0 ? "server" : "rsu" + std::to_string(l.peer);
        recordScalar(("packetsSentTo_" + to).c_str(), l.packetsSent);
        recordScalar(("retransmissionsTo_" + to).c_str(), l.retransmissions);
        recordScalar(("bytesSentTo_" + to).c_str(), l.bytesSent);
        recordScalar(("lostFrom_" + to).c_str(), l.lostOnArrival);
        recordScalar(("gaveUpTo_" + to).c_str(), l.gaveUp);
    }
    recordScalar("unackedAtEnd", unacked.size());
    if (--openPorts <= 0 && csv) {
        std::fclose(csv);
        csv = nullptr;
    }
}

} // namespace veyra
