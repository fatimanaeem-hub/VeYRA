//
// VEYRA - vehicle (sensor node) application. See VeyraVehicleApp.h.
//
package veyra;

import org.car2x.veins.modules.application.ieee80211p.DemoBaseApplLayer;

simple VeyraVehicleApp extends DemoBaseApplLayer
{
    parameters:
        @class(veyra::VeyraVehicleApp);
        int maxVehicles = default(20);        // only the first N cars SUMO inserts take part (-1 = all); match gateway_service.py --vehicles
        int handshakeBytes = default(1125B) @unit(B);   // C1 || C2 on the air (ML-KEM-768)
        int readingBytes = default(150B) @unit(B);      // C_ij || tso || PD_ij
        double readingInterval = default(1s) @unit(s);
        double handshakeTimeout = default(1s) @unit(s); // retry if no C3 by then
        double beaconTimeout = default(2.5s) @unit(s);  // RSU counts as out of range after this long without a beacon
        string handoverPolicy = default("rssi");       // "rssi" or "distance"
        double minRssi @unit(dBm) = default(-89dBm);    // rssi: do not handshake with an RSU weaker than this
        double handoverHysteresis @unit(dB) = default(3dB); // rssi: switch only to an RSU this much stronger
        double handoverMargin = default(50m) @unit(m);  // distance: switch only if the new RSU is this much closer
        int compromisedIndex = default(3);              // node[N] is an attacker (-1 = nobody)
        double fakeSpeedKmh = default(250);             // fakeSpeed attack: reports fakeSpeedKmh + uniform(0, 20)
        double attackStart = default(20s) @unit(s);     // seconds after that car enters the map

        // ---- Iteration 2: data-falsification attacks for the detector dataset (ATTACKS.md) ----
        // Registered cars with valid keys that lie BEFORE signing. Parameters match VeReMi NextGen.
        string attackType = default("fakeSpeed");       // fakeSpeed (Phase 3 behaviour) | constSpeedOffset | randomSpeedOffset |
                                                        // constPosOffset | randomPosOffset | suddenStop | zeroSpeed |
                                                        // feignedBraking | dataReplay | dos | mixed (each attacker picks one of the 9)
        double attackerFraction = default(0);           // > 0: each car is ALSO an attacker with this probability (NextGen: 0.2)
        bool attackerSpread = default(false);           // true: EXACTLY attackerFraction of the cars attack, spread evenly
                                                        //   (random start per seed); with "mixed" the attackers rotate through the 9 attacks
        double speedOffsetMin = default(1.0);           // m/s, size of a speed offset (random sign)
        double speedOffsetMax = default(7.0);           // m/s
        double posOffsetMin = default(35m) @unit(m);    // size of a position offset (random direction)
        double posOffsetMax = default(90m) @unit(m);
        double stopDelayMax = default(40s) @unit(s);    // suddenStop: freezes at attackStart + uniform(0, stopDelayMax)
        double feignedBrakingProb = default(0.4);       // feignedBraking: share of messages with a fake deceleration
        double feignedBrakingMin = default(1.0);        // m/s^2 (reported as negative acceleration)
        double feignedBrakingMax = default(10.0);       // m/s^2
        double dosFactor = default(6);                  // dos: readings per readingInterval (NextGen: 6 Hz)
        double replayVictimTimeout = default(5s) @unit(s); // dataReplay: pick a new victim after not hearing it this long

        // ---- Iteration 2: honest-but-unusual manoeuvres (labelled honest; keep the detector from flagging them) ----
        double honestEventProb = default(0);            // share of honest cars that make ONE manoeuvre
        double eventWindowStart = default(10s) @unit(s);  // when, after entering the map
        double eventWindowEnd = default(150s) @unit(s);
        double hardBrakeHold = default(3s) @unit(s);    // hard_brake: SUMO brakes towards 20% of the speed for this long
        double stallDuration = default(15s) @unit(s);   // stall: the car stops for this long
        // Sensor noise added to EVERY reading (honest and attacker), so honest data is not perfect.
        // 0 = off (Phase 3). The DS-* configs use values tuned to VeReMi NextGen (ATTACKS.md).
        double posNoiseStd = default(0m) @unit(m);      // per axis
        double speedNoiseStd = default(0mps) @unit(mps);
        double headingNoiseStd = default(0deg) @unit(deg);
        double accelNoiseStd = default(0);              // m/s^2

        @signal[handshakeLatency](type=simtime_t);
        @statistic[handshakeLatency](title="handshake latency (successful request -> C3 received)"; unit=s; record=vector,stats,histogram);
        @signal[timeToSession](type=simtime_t);
        @statistic[timeToSession](title="time to session (first request -> C3 received, including retries)"; unit=s; record=vector,stats,histogram);
        @signal[readingSent](type=long);
        @statistic[readingSent](title="readings sent"; record=count);
}
