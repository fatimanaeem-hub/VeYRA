//
// VEYRA Phase 3b - wired backhaul port of an RSU (or of the server).
//
// Each RSU gets one of these next to its 802.11p stack. Its gates are
// connected by OMNeT++ DatarateChannels (delay, data rate, packet error rate)
// to every other RSU and to the server, so gateway-to-gateway traffic pays a
// real propagation + serialisation delay and can be lost.
//
// Reliability: like the TCP connections a real backhaul would use, every
// packet is acknowledged and retransmitted after a timeout (doubling each
// time) until it is acknowledged. Delivery is reliable but not ordered, so
// the gateway service buffers transactions whose parents have not arrived
// (orphans). Loss therefore shows up as extra delay and extra bytes, exactly
// as it would on a real link.
//
// The node's application receives packets through BackhaulUser::onBackhaul.
//

#pragma once

#include <cstdio>
#include <deque>
#include <map>
#include <set>
#include <string>
#include <vector>

#include <omnetpp.h>

#include "veyra/VeyraMessages_m.h"

namespace veyra {

// Implemented by VeyraRsuApp and VeyraServerApp.
class BackhaulUser {
public:
    virtual ~BackhaulUser() = default;
    // Takes ownership of the packet.
    virtual void onBackhaul(VeyraBackhaulPkt* pkt) = 0;
};

class VeyraBackhaulPort : public omnetpp::cSimpleModule {
public:
    ~VeyraBackhaulPort() override;

    // Send payloadBytes of 'kind' about txId to node dst (-1 = server).
    // Returns false if there is no link to dst.
    bool sendTo(int dst, const std::string& kind, const std::string& txId, long payloadBytes);

    int nodeIndex() const
    {
        return self;
    }
    bool hasPeer(int node) const
    {
        return gateOf.count(node) > 0;
    }

protected:
    int numInitStages() const override
    {
        return 2;
    }
    void initialize(int stage) override;
    void handleMessage(omnetpp::cMessage* msg) override;
    void finish() override;

    struct Link {
        int peer = 0;                   // node index at the other end
        std::deque<VeyraBackhaulPkt*> queue;
        omnetpp::cMessage* drainTimer = nullptr;
        omnetpp::simtime_t rto;
        long nextSeq = 0;
        // statistics
        long packetsSent = 0;           // first transmissions
        long retransmissions = 0;
        long bytesSent = 0;             // everything that left this port, incl. ACKs and resends
        long acksSent = 0;
        long lostOnArrival = 0;         // arrived with bit errors (counted at the receiver)
        long gaveUp = 0;
    };

    struct Unacked {
        VeyraBackhaulPkt* copy = nullptr;
        omnetpp::cMessage* timer = nullptr;
        omnetpp::simtime_t rto;
    };

    void enqueue(int gateIdx, VeyraBackhaulPkt* pkt);
    void drain(int gateIdx);
    void onTimeout(omnetpp::cMessage* timer);
    void onArrival(VeyraBackhaulPkt* pkt, int gateIdx);
    BackhaulUser* user();
    void csvRow(const VeyraBackhaulPkt* pkt, const char* event);

    int self = 0;                        // this node's index (-1 = server)
    std::string nodeName;
    long headerBytes = 0;
    long ackBytes = 0;
    omnetpp::simtime_t rtoMin;
    int maxAttempts = 0;

    std::vector<Link> links;             // by gate index
    std::map<int, int> gateOf;           // peer node -> gate index
    std::map<std::pair<int, long>, Unacked> unacked;      // (peer, seq)
    std::map<omnetpp::cMessage*, std::pair<int, long>> timerKey;
    std::set<std::pair<int, long>> delivered;              // (src, seq) already passed up

    omnetpp::simsignal_t oneWayDelaySignal;

    static std::FILE* csv;
    static int openPorts;
};

} // namespace veyra
