//
// VEYRA - RSU application: the bridge between the 802.11p radio inside
// OMNeT++ and the gateway service (gateway_service.py) outside it.
//
//   vehicle --802.11p--> rsu[j] --local TCP--> GW-j in gateway_service.py
//
// * Beacons every second so vehicles know it is there.
// * Handshake request arrives over the air -> HANDSHAKE to the gateway ->
//   if accepted, C3 goes back over the air after the gateway's real
//   processing time (proc_ms).
// * Reading arrives over the air -> READING to the gateway (Alg. 3).
// * Every second: TICK (aggregate, seal, publish, finalise).
//
// The gateway is one CPU: with modelGatewayCpu, work that arrives while it
// is still busy waits its turn (queue_ms), so post-quantum processing cost
// turns into simulated delay.
//
// Phase 3b (ledger = "replicated"): every gateway keeps its own ledger. What
// the gateway wants to tell other gateways (a new transaction, a signature
// share, a finality certificate) comes back in the reply's "outbox"; the RSU
// sends it over the wired backhaul (VeyraBackhaulPort "bh") once the gateway
// has finished the work, and hands what arrives from other RSUs to its
// gateway as GOSSIP / SIG_SHARE / FINAL - again queued behind the gateway CPU.
//

#pragma once

#include <string>

#include "veins/modules/application/ieee80211p/DemoBaseApplLayer.h"
#include "veyra/GatewayLink.h"
#include "veyra/VeyraBackhaulPort.h"
#include "veyra/VeyraMessages_m.h"

namespace veyra {

class VeyraRsuApp : public veins::DemoBaseApplLayer, public BackhaulUser {
public:
    // Folder of the current run (VEYRA/results/omnet-run-<time>), "" before
    // the first RSU initialises. Vehicles write vehicles.csv there.
    static const std::string& resultsRunDir()
    {
        return runDir;
    }

    ~VeyraRsuApp() override;
    void initialize(int stage) override;
    void finish() override;
    void onBackhaul(VeyraBackhaulPkt* pkt) override;

protected:
    void onWSM(veins::BaseFrame1609_4* wsm) override;
    void handleSelfMsg(omnetpp::cMessage* msg) override;

    void onHandshakeReq(VeyraHandshakeReq* req);
    void onReading(VeyraReading* r);
    void doTick();
    void sendBeacon();

    std::string rpc(const std::string& json);
    // Phase 3b: send the reply's outbox over the backhaul (each message when
    // the gateway work that began at 'start' produced it), and count/log any
    // transactions the reply says were finalised.
    void sendOutbox(const std::string& reply, omnetpp::simtime_t start);
    void noteFinalised(const std::string& reply, omnetpp::simtime_t start, double procMs, long bytes, const std::string& source);
    omnetpp::simtime_t gatewayStart(); // when the gateway CPU can start new work
    void gatewayBusy(omnetpp::simtime_t start, double procMs);

    // CSV with one row per message the RSU handled (shared by all RSUs).
    void openCsv(const std::string& resultsDir);
    void csvRow(const std::string& type, const std::string& vehicle, const std::string& mode, const std::string& truth, omnetpp::simtime_t sentAt, omnetpp::simtime_t arrivedAt, double queueMs, double procMs, double vehicleMs, const std::string& reply, const std::string& stage, long bytes, const VeyraReading* r, const std::string& extra);

    // parameters
    int rsuIndex = 0;
    std::string host;
    int port = 0;
    int beaconBytes = 0;
    int handshakeRespBytes = 0;
    omnetpp::simtime_t rsuBeaconInterval;
    omnetpp::simtime_t tickInterval;
    bool modelGatewayCpu = true;
    std::string ledgerMode = "shared";
    VeyraBackhaulPort* bh = nullptr;

    // state
    GatewayLink link;
    std::string gatewayName;
    long requestId = 0;
    omnetpp::simtime_t busyUntil;
    omnetpp::cMessage* beaconTimer = nullptr;
    omnetpp::cMessage* tickTimer = nullptr;
    double x = 0;
    double y = 0;
    bool guiMarkerAdded = false;

    // statistics
    long handshakesOk = 0;
    long handshakesRejected = 0;
    long readingsAccepted = 0;
    long readingsRejected = 0;
    long txPublished = 0;
    long txFinalised = 0;
    long maliciousFinalised = 0;
    long ticksDeferred = 0;
    long backhaulIn = 0;
    long backhaulOut = 0;
    omnetpp::simsignal_t airDelaySignal;
    omnetpp::simsignal_t queueDelaySignal;
    omnetpp::simsignal_t e2eDelaySignal;
    omnetpp::simsignal_t handshakeProcSignal;
    omnetpp::simsignal_t tickProcSignal;

    // shared across all RSUs of a run
    static std::FILE* csv;
    static std::string runDir;
    static int openRsus;
};

} // namespace veyra
