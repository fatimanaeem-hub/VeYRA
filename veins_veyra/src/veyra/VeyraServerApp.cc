//
// VEYRA Phase 3b - server node on the backhaul. See VeyraServerApp.h.
//

#include "veyra/VeyraServerApp.h"

using namespace omnetpp;

namespace veyra {

Define_Module(VeyraServerApp);

void VeyraServerApp::initialize()
{
    arrivalSignal = registerSignal("txArrivalDelay");
}

void VeyraServerApp::handleMessage(cMessage* msg)
{
    delete msg; // nothing is sent to the application directly
}

void VeyraServerApp::onBackhaul(VeyraBackhaulPkt* pkt)
{
    Enter_Method_Silent();
    take(pkt);
    bytesReceived += pkt->getPayloadBytes();
    if (std::string(pkt->getName()) == "GOSSIP") {
        txReceived++;
        emit(arrivalSignal, simTime() - pkt->getFirstSentAt());
    }
    else if (std::string(pkt->getName()) == "FINAL") {
        finalsReceived++;
    }
    delete pkt;
}

void VeyraServerApp::finish()
{
    recordScalar("transactionsReceived", txReceived);
    recordScalar("certificatesReceived", finalsReceived);
    recordScalar("payloadBytesReceived", bytesReceived);
}

} // namespace veyra
