//
// VEYRA - vehicle (sensor node) application.
//
// Listens for RSU beacons, picks the nearest RSU it can hear, runs the
// Alg. 2 handshake with it over 802.11p (again on every handover), then
// sends one sensor reading per second to the RSU it has a session with.
// One vehicle (compromisedIndex) starts reporting false speeds after
// attackStart: registered, valid keys, false data.
//
// Iteration 2 (ATTACKS.md): attackType selects one of nine data-falsification
// attacks matched to VeReMi NextGen, attackerFraction makes a share of the
// cars attackers, and honestEventProb lets honest cars hard-brake or stall.
// Every reading carries evaluation labels (truth, attackType, event) that are
// logged to messages.csv and never used by the protocol.
//

#pragma once

#include <map>
#include <string>
#include <vector>

#include "veins/modules/application/ieee80211p/DemoBaseApplLayer.h"
#include "veyra/VeyraMessages_m.h"

namespace veyra {

class VeyraVehicleApp : public veins::DemoBaseApplLayer {
public:
    ~VeyraVehicleApp() override;
    void initialize(int stage) override;
    void finish() override;

protected:
    void onWSM(veins::BaseFrame1609_4* wsm) override;
    void handleSelfMsg(omnetpp::cMessage* msg) override;

    void onBeacon(VeyraBeacon* b);
    void onHandshakeResp(VeyraHandshakeResp* r);
    void chooseRsu();
    void sendHandshake();
    void sendReading();
    bool heardRecently(int rsu) const;

    // Iteration 2
    struct Captured { // a reading overheard from another car (dataReplay)
        double x = 0, y = 0, speedKmh = 0, accel = 0, heading = 0;
        omnetpp::simtime_t at;
    };
    void captureForReplay(const VeyraReading* r);
    void onEventTimer();
    double randomSign() { return uniform(0, 1) < 0.5 ? -1.0 : 1.0; }
    omnetpp::simtime_t currentReadingInterval() const;

    struct RsuSeen {
        omnetpp::simtime_t lastHeard;
        double x = 0;
        double y = 0;
        double rssi = -200; // dBm of the last beacon heard
    };
    struct Attempt { // one handshake request, for handshakes.csv
        omnetpp::simtime_t sentAt;
        int rsu;
        int attempt;
        double rssi;
        double distance;
        bool ok;
    };
    double distanceTo(int rsu) const;
    void updateLook(); // colours in Qtenv and (with sumoGui) in sumo-gui

    // parameters
    bool active = false;
    int handshakeBytes = 0;
    int readingBytes = 0;
    omnetpp::simtime_t readingInterval;
    omnetpp::simtime_t handshakeTimeout;
    omnetpp::simtime_t beaconTimeout;
    double handoverMargin = 0;
    bool rssiPolicy = true;
    double minRssi = 0;
    double hysteresis = 0;
    bool compromised = false;
    double fakeSpeedKmh = 0;
    bool guiOn = false;
    omnetpp::simtime_t attackStart;

    // Iteration 2 parameters and per-car state
    std::string attackType;              // what this car does if it is an attacker
    double speedOffsetMin = 0, speedOffsetMax = 0;
    double posOffsetMin = 0, posOffsetMax = 0;
    double feignedBrakingProb = 0, feignedBrakingMin = 0, feignedBrakingMax = 0;
    double posNoiseStd = 0, speedNoiseStd = 0, headingNoiseStd = 0, accelNoiseStd = 0;
    double dosFactor = 1;
    omnetpp::simtime_t replayVictimTimeout;
    double speedOffsetMs = 0;            // constSpeedOffset: this car's fixed offset (m/s)
    double posOffsetX = 0, posOffsetY = 0; // constPosOffset: this car's fixed offset (m)
    omnetpp::simtime_t stopAt;           // suddenStop: when the reported position freezes
    bool stopped = false;
    double stopX = 0, stopY = 0;
    std::string victim;                  // dataReplay: car whose readings are replayed
    Captured victimLast;
    bool haveVictimReading = false;
    std::string eventName;               // honest manoeuvre planned for this car ("" = none)
    omnetpp::simtime_t eventAt, eventEnd;
    omnetpp::simtime_t eventLabelUntil;  // readings are labelled with the event until the car has recovered
    bool eventActive = false;
    omnetpp::simtime_t hardBrakeHold, stallDuration;
    omnetpp::cMessage* eventTimer = nullptr;

    // state
    std::string name;
    omnetpp::simtime_t createdAt;
    std::map<int, RsuSeen> rsus;
    int targetRsu = -1; // RSU we want a session with
    int sessionRsu = -1; // RSU we have a session with
    int lastSessionRsu = -1; // for counting handovers
    bool handshakePending = false;
    omnetpp::simtime_t handshakeSentAt;
    omnetpp::simtime_t handshakeFirstSentAt; // first attempt for the current RSU
    int handshakeAttempt = 0;
    long seq = 0;
    bool lyingNow = false;
    int lookState = -99; // last colour shown
    double lastSpeed = -1;
    omnetpp::simtime_t lastSpeedAt;

    omnetpp::cMessage* readingTimer = nullptr;
    omnetpp::cMessage* handshakeTimer = nullptr;

    // statistics
    long readingsSent = 0;
    long readingsNoSession = 0; // not sent: no RSU in range / no session yet
    long readingsDuringHandshake = 0; // not sent: switching RSU
    long handshakesSent = 0;
    long handshakeRetries = 0;
    long sessions = 0;
    long handovers = 0;
    long falseReadingsSent = 0;
    long readingsReplayed = 0;
    long eventsDone = 0;
    std::vector<Attempt> attempts;
    double handshakeLatencySum = 0;
    double handshakeLatencyMax = 0;
    double timeToSessionSum = 0;
    double timeToSessionMax = 0;
    omnetpp::simsignal_t handshakeLatencySignal;
    omnetpp::simsignal_t timeToSessionSignal;
    omnetpp::simsignal_t readingSentSignal;
};

} // namespace veyra
