//
// VEYRA Phase 3b - server node on the backhaul. It holds no ledger logic of
// its own here (the server's work runs in gateway_service.py); it receives
// the transactions and certificates the gateways send it, so the server link
// carries its real traffic and the arrival delay is measured.
//

#pragma once

#include <omnetpp.h>

#include "veyra/VeyraBackhaulPort.h"

namespace veyra {

class VeyraServerApp : public omnetpp::cSimpleModule, public BackhaulUser {
public:
    void onBackhaul(VeyraBackhaulPkt* pkt) override;

protected:
    void initialize() override;
    void handleMessage(omnetpp::cMessage* msg) override;
    void finish() override;

    long txReceived = 0;
    long finalsReceived = 0;
    long bytesReceived = 0;
    omnetpp::simsignal_t arrivalSignal;
};

} // namespace veyra
