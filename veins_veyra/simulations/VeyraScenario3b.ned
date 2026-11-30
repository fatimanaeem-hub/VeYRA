//
// VEYRA Phase 3b scenario: as VeyraScenario (Erlangen, SUMO cars, numRsus
// RSUs, attacker "eve"), plus a wired backhaul. Every RSU is linked to every
// other RSU and to the server node; each gateway keeps its own ledger and the
// gateways exchange transactions, signature shares and certificates over
// these links.
//
// Link profile (set in omnetpp.ini): one-way delay, data rate and packet
// error rate, the same for every link.
//

import org.car2x.veins.nodes.RSU;
import org.car2x.veins.nodes.Scenario;
import veyra.VeyraRSU;
import veyra.VeyraServer;

network VeyraScenario3b extends Scenario
{
    parameters:
        int numRsus = default(3);   // must match the number of ports given to gateway_service.py
        bool sumoGui = default(false);
        double sumoGuiZoom = default(1000);
        bool sumoGuiFollow = default(true);
        double backhaulDelay @unit(s) = default(2ms);      // one way, per link
        double backhaulDatarate @unit(bps) = default(1Gbps);
        double backhaulPer = default(0);                   // packet error rate per link
    types:
        channel Backhaul extends ned.DatarateChannel
        {
        }
    submodules:
        rsu[numRsus]: VeyraRSU {
            @display("i=veins/sign/yellowdiamond;is=vs");
        }
        eve: RSU {
            @display("i=device/antennatower;is=vs;i2=status/excl3");
        }
        server: VeyraServer {
            @display("p=1250,150;is=s");
        }
    connections allowunconnected:
        for i=0..numRsus-1, for j=i+1..numRsus-1 {
            rsu[i].backhaul++ <--> Backhaul {  delay = parent.backhaulDelay; datarate = parent.backhaulDatarate; per = parent.backhaulPer; } <--> rsu[j].backhaul++;
        }
        for i=0..numRsus-1 {
            rsu[i].backhaul++ <--> Backhaul {  delay = parent.backhaulDelay; datarate = parent.backhaulDatarate; per = parent.backhaulPer; } <--> server.backhaul++;
        }
}
