//
// VEYRA Phase 3b - wired backhaul port (see VeyraBackhaulPort.h).
//
package veyra;

simple VeyraBackhaulPort
{
    parameters:
        int headerBytes = default(52B) @unit(B);   // TCP/IP header per packet
        int ackBytes = default(52B) @unit(B);
        double rtoMin = default(50ms) @unit(s);    // retransmission timeout floor
        int maxAttempts = default(12);
        @class(veyra::VeyraBackhaulPort);
        @display("i=block/rxtx;is=s");
        @signal[backhaulDelay](type=simtime_t);
        @statistic[backhaulDelay](title="backhaul delivery delay (first send -> delivered)"; unit=s; record=vector,stats,histogram);
    gates:
        inout port[];
}

//
// An RSU with a wired backhaul: Veins' RSU plus the port above. Its
// application (VeyraRsuApp) finds the port as the sibling module "bh".
//
module VeyraRSU extends org.car2x.veins.nodes.RSU
{
    gates:
        inout backhaul[];
    submodules:
        bh: VeyraBackhaulPort;
    connections:
        for i=0..sizeof(backhaul)-1 {
            bh.port++ <--> backhaul[i];
        }
}

//
// The server (trust anchor, archive of BC_Data): receives every published
// transaction and every finality certificate over the backhaul.
//
simple VeyraServerApp
{
    parameters:
        @class(veyra::VeyraServerApp);
        @display("i=device/server");
        @signal[txArrivalDelay](type=simtime_t);
        @statistic[txArrivalDelay](title="publish -> transaction at server"; unit=s; record=stats,histogram);
}

module VeyraServer
{
    parameters:
        @display("i=device/server2");
    gates:
        inout backhaul[];
    submodules:
        appl: VeyraServerApp;
        bh: VeyraBackhaulPort;
    connections:
        for i=0..sizeof(backhaul)-1 {
            bh.port++ <--> backhaul[i];
        }
}
