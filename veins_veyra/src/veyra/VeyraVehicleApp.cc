//
// VEYRA - vehicle (sensor node) application. See VeyraVehicleApp.h.
//

#include "veyra/VeyraVehicleApp.h"

#include <algorithm>
#include <cmath>

#include "veins/base/phyLayer/PhyToMacControlInfo.h"
#include "veins/modules/mobility/traci/TraCIMobility.h"
#include "veins/modules/phy/DeciderResult80211.h"
#include "veyra/VeyraGui.h"
#include "veyra/VeyraRsuApp.h"

#include <cstdio>

using namespace omnetpp;
using veins::BaseFrame1609_4;

namespace veyra {

Define_Module(VeyraVehicleApp);

static const double kPi = 3.14159265358979323846;

enum VehicleTimerKind {
    READING_TIMER = 100,
    HANDSHAKE_TIMER = 101,
    EVENT_TIMER = 102
};

// Iteration 2: the attacks attackType may name (ATTACKS.md).
static bool knownAttack(const std::string& a)
{
    static const char* known[] = {"fakeSpeed", "constSpeedOffset", "randomSpeedOffset", "constPosOffset",
            "randomPosOffset", "suddenStop", "zeroSpeed", "feignedBraking", "dataReplay", "dos", "mixed"};
    for (const char* k : known)
        if (a == k) return true;
    return false;
}

void VeyraVehicleApp::initialize(int stage)
{
    DemoBaseApplLayer::initialize(stage);
    if (stage == 0) {
        int index = getParentModule()->getIndex();
        int maxVehicles = par("maxVehicles");
        active = maxVehicles < 0 || index < maxVehicles;

        handshakeBytes = par("handshakeBytes");
        readingBytes = par("readingBytes");
        readingInterval = par("readingInterval");
        handshakeTimeout = par("handshakeTimeout");
        beaconTimeout = par("beaconTimeout");
        handoverMargin = par("handoverMargin");
        std::string policy = par("handoverPolicy").stdstringValue();
        if (policy != "rssi" && policy != "distance") throw cRuntimeError("handoverPolicy must be \"rssi\" or \"distance\"");
        rssiPolicy = policy == "rssi";
        minRssi = par("minRssi");
        hysteresis = par("handoverHysteresis");
        compromised = (index == par("compromisedIndex").intValue());
        fakeSpeedKmh = par("fakeSpeedKmh");
        attackStart = par("attackStart");
        guiOn = gui::enabled(this);

        // Iteration 2 parameters
        attackType = par("attackType").stdstringValue();
        if (!knownAttack(attackType)) throw cRuntimeError("unknown attackType \"%s\" (see ATTACKS.md)", attackType.c_str());
        speedOffsetMin = par("speedOffsetMin").doubleValue();
        speedOffsetMax = par("speedOffsetMax").doubleValue();
        posOffsetMin = par("posOffsetMin").doubleValue();
        posOffsetMax = par("posOffsetMax").doubleValue();
        feignedBrakingProb = par("feignedBrakingProb").doubleValue();
        feignedBrakingMin = par("feignedBrakingMin").doubleValue();
        feignedBrakingMax = par("feignedBrakingMax").doubleValue();
        dosFactor = std::max(1.0, par("dosFactor").doubleValue());
        replayVictimTimeout = par("replayVictimTimeout");
        hardBrakeHold = par("hardBrakeHold");
        stallDuration = par("stallDuration");
        posNoiseStd = par("posNoiseStd").doubleValue();
        speedNoiseStd = par("speedNoiseStd").doubleValue();
        headingNoiseStd = par("headingNoiseStd").doubleValue();
        accelNoiseStd = par("accelNoiseStd").doubleValue();

        handshakeLatencySignal = registerSignal("handshakeLatency");
        timeToSessionSignal = registerSignal("timeToSession");
        readingSentSignal = registerSignal("readingSent");

        readingTimer = new cMessage("reading", READING_TIMER);
        handshakeTimer = new cMessage("handshakeTimeout", HANDSHAKE_TIMER);
        createdAt = simTime();

        // Iteration 2. Random draws happen only when the new features are switched on,
        // so the Phase 3 configurations (fakeSpeed, attackerFraction 0) give identical runs.
        double fraction = par("attackerFraction").doubleValue();
        static const char* mix[] = {"constSpeedOffset", "randomSpeedOffset", "constPosOffset", "randomPosOffset",
                "suddenStop", "zeroSpeed", "feignedBraking", "dataReplay", "dos"};
        if (par("attackerSpread").boolValue() && fraction > 0) {
            // Exactly `fraction` of the cars, evenly spread (e.g. every 5th car for 0.2). The first car
            // (index 0, always created first) draws where the pattern starts, so each seed differs.
            static int runOffset = 0;
            if (index == 0) runOffset = intuniform(0, 999);
            double a = (index + runOffset) * fraction;
            if (active && !compromised) compromised = std::floor(a + fraction) > std::floor(a);
            if (compromised && attackType == "mixed") // consecutive attackers get consecutive attacks
                attackType = mix[((long) std::floor(a + fraction) + runOffset) % 9];
        }
        else if (active && !compromised && fraction > 0) {
            compromised = uniform(0, 1) < fraction;
        }
        if (compromised && attackType == "mixed") attackType = mix[intuniform(0, 8)]; // each attacker: one of the 9
        if (compromised && attackType != "fakeSpeed") {
            speedOffsetMs = randomSign() * uniform(speedOffsetMin, speedOffsetMax);
            double angle = uniform(0, 2 * kPi);
            double size = uniform(posOffsetMin, posOffsetMax);
            posOffsetX = size * std::cos(angle);
            posOffsetY = size * std::sin(angle);
            stopAt = createdAt + attackStart + uniform(0, par("stopDelayMax").doubleValue());
        }
        double eventProb = par("honestEventProb").doubleValue();
        if (active && !compromised && eventProb > 0 && uniform(0, 1) < eventProb) {
            eventName = uniform(0, 1) < 0.5 ? "hard_brake" : "stall";
            eventAt = createdAt + uniform(par("eventWindowStart").doubleValue(), par("eventWindowEnd").doubleValue());
            eventTimer = new cMessage("honestEvent", EVENT_TIMER);
        }
    }
    else if (stage == 1) {
        name = mobility ? mobility->getExternalId() : getParentModule()->getFullName();
        if (!active) return;
        // Readings start somewhere in the first interval so the cars do not
        // all transmit in the same instant.
        scheduleAt(simTime() + uniform(0, readingInterval.dbl()), readingTimer);
        if (compromised) {
            EV_WARN << name << " is an attacker (" << attackType << ") from "
                    << (createdAt + attackStart) << " s" << endl;
        }
        if (eventTimer) scheduleAt(eventAt, eventTimer);
    }
}

VeyraVehicleApp::~VeyraVehicleApp()
{
    cancelAndDelete(readingTimer);
    cancelAndDelete(handshakeTimer);
    cancelAndDelete(eventTimer);
}

void VeyraVehicleApp::finish()
{
    DemoBaseApplLayer::finish();
    if (!active) return;
    recordScalar("readingsSent", readingsSent);
    recordScalar("readingsNotSentNoSession", readingsNoSession);
    recordScalar("readingsNotSentDuringHandshake", readingsDuringHandshake);
    recordScalar("handshakesSent", handshakesSent);
    recordScalar("handshakeRetries", handshakeRetries);
    recordScalar("sessionsEstablished", sessions);
    recordScalar("handovers", handovers);
    recordScalar("falseReadingsSent", falseReadingsSent);
    recordScalar("readingsReplayed", readingsReplayed);
    recordScalar("honestEvents", eventsDone);
    if (gui::followedVehicle == name) { // let another car take the camera
        gui::followedVehicle.clear();
        gui::followingCompromised = false;
    }

    // One row per car in VEYRA/results/omnet-run-<time>/vehicles.csv
    const std::string& dir = VeyraRsuApp::resultsRunDir();
    if (dir.empty()) return;
    std::FILE* f = std::fopen((dir + "/vehicles.csv").c_str(), "a");
    if (!f) return;
    std::fprintf(f, "%s,%s,%.3f,%.3f,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%.3f,%.3f,%.3f,%.3f,%s,%s\n", name.c_str(),
            getParentModule()->getFullName(), createdAt.dbl(), simTime().dbl(), readingsSent, readingsNoSession,
            readingsDuringHandshake, handshakesSent, handshakeRetries, sessions, handovers, falseReadingsSent,
            sessions > 0 ? handshakeLatencySum / sessions * 1000.0 : 0.0, handshakeLatencyMax * 1000.0,
            sessions > 0 ? timeToSessionSum / sessions * 1000.0 : 0.0, timeToSessionMax * 1000.0,
            compromised ? attackType.c_str() : "none", eventsDone > 0 ? eventName.c_str() : "");
    std::fclose(f);

    // One row per handshake request in handshakes.csv
    std::FILE* h = std::fopen((dir + "/handshakes.csv").c_str(), "a");
    if (!h) return;
    for (auto& a : attempts) {
        std::fprintf(h, "%s,%.6f,rsu[%d],%d,%d,%.2f,%.1f,%d\n", name.c_str(), a.sentAt.dbl(), a.rsu, a.attempt,
                handshakeBytes, a.rssi, a.distance, a.ok ? 1 : 0);
    }
    std::fclose(h);
}

bool VeyraVehicleApp::heardRecently(int rsu) const
{
    auto it = rsus.find(rsu);
    return it != rsus.end() && simTime() - it->second.lastHeard <= beaconTimeout;
}

void VeyraVehicleApp::onWSM(BaseFrame1609_4* wsm)
{
    if (!active) return;
    if (auto* b = dynamic_cast<VeyraBeacon*>(wsm)) {
        onBeacon(b);
    }
    else if (auto* r = dynamic_cast<VeyraHandshakeResp*>(wsm)) {
        onHandshakeResp(r);
    }
    else if (auto* rd = dynamic_cast<VeyraReading*>(wsm)) {
        // Only a dataReplay attacker listens to other cars' readings.
        if (compromised && attackType == "dataReplay") captureForReplay(rd);
    }
    // Other cars' handshake requests are ignored.
}

void VeyraVehicleApp::onBeacon(VeyraBeacon* b)
{
    RsuSeen& s = rsus[b->getRsuIndex()];
    s.lastHeard = simTime();
    s.x = b->getRsuX();
    s.y = b->getRsuY();
    auto* res = dynamic_cast<veins::DeciderResult80211*>(veins::PhyToMacControlInfo::getDeciderResult(b));
    if (res) s.rssi = res->getRecvPower_dBm();
    chooseRsu();
}

double VeyraVehicleApp::distanceTo(int rsu) const
{
    auto it = rsus.find(rsu);
    if (it == rsus.end()) return -1;
    double dx = it->second.x - curPosition.x;
    double dy = it->second.y - curPosition.y;
    return std::sqrt(dx * dx + dy * dy);
}

// Which RSU to have a session with.
//
// "rssi" (default): the strongest beacon heard in the last beaconTimeout, but
// only if it is at least minRssi (weaker RSUs can be heard but handshakes
// with them often fail). Switch only when the new RSU is handoverHysteresis dB stronger, or
// the current one is lost or too weak.
//
// "distance": the nearest RSU heard; switch when it is handoverMargin metres
// closer than the current one.
void VeyraVehicleApp::chooseRsu()
{
    if (rssiPolicy) {
        int best = -1;
        double bestRssi = -1e9;
        for (auto& kv : rsus) {
            if (!heardRecently(kv.first)) continue;
            if (kv.second.rssi > bestRssi) {
                bestRssi = kv.second.rssi;
                best = kv.first;
            }
        }
        bool currentOk = targetRsu >= 0 && heardRecently(targetRsu) && rsus[targetRsu].rssi >= minRssi;
        if (best < 0 || bestRssi < minRssi) { // nothing usable in range
            if (!currentOk) targetRsu = -1;
            return;
        }
        if (currentOk && (best == targetRsu || bestRssi < rsus[targetRsu].rssi + hysteresis)) return;
        targetRsu = best;
        if (sessionRsu != targetRsu) {
            handshakeAttempt = 0;
            sendHandshake();
        }
        return;
    }

    int best = -1;
    double bestDist = 1e18;
    double targetDist = 1e18;
    for (auto& kv : rsus) {
        if (!heardRecently(kv.first)) continue;
        double dx = kv.second.x - curPosition.x;
        double dy = kv.second.y - curPosition.y;
        double d = std::sqrt(dx * dx + dy * dy);
        if (kv.first == targetRsu) targetDist = d;
        if (d < bestDist) {
            bestDist = d;
            best = kv.first;
        }
    }

    if (best < 0) { // nothing in range
        targetRsu = -1;
        return;
    }
    bool keep = targetRsu >= 0 && heardRecently(targetRsu) && bestDist > targetDist - handoverMargin;
    if (keep) return;
    if (best == targetRsu) return;

    targetRsu = best;
    if (sessionRsu != targetRsu) {
        handshakeAttempt = 0;
        sendHandshake();
    }
}

void VeyraVehicleApp::sendHandshake()
{
    if (targetRsu < 0) return;
    // Once this request reaches the gateway side, the old session key is
    // replaced, so the old session must not be used any more.
    if (sessionRsu >= 0 && sessionRsu != targetRsu) sessionRsu = -1;
    updateLook();
    auto* req = new VeyraHandshakeReq("HandshakeReq");
    populateWSM(req);
    req->setByteLength(handshakeBytes);
    req->setVehicle(name.c_str());
    req->setDstRsu(targetRsu);
    req->setMode("normal");
    req->setSentAt(simTime());
    req->setAttempt(++handshakeAttempt);
    if (handshakeAttempt == 1) handshakeFirstSentAt = simTime();
    attempts.push_back({simTime(), targetRsu, handshakeAttempt, rsus[targetRsu].rssi, distanceTo(targetRsu), false});
    sendDown(req);

    handshakesSent++;
    if (handshakeAttempt > 1) handshakeRetries++;
    handshakePending = true;
    handshakeSentAt = simTime();
    cancelEvent(handshakeTimer);
    scheduleAt(simTime() + handshakeTimeout, handshakeTimer);
}

void VeyraVehicleApp::onHandshakeResp(VeyraHandshakeResp* r)
{
    if (name != r->getVehicle()) return; // someone else's
    if (!handshakePending || r->getSrcRsu() != targetRsu) return; // stale reply
    for (auto& a : attempts)
        if (a.sentAt == r->getReqSentAt() && a.rsu == r->getSrcRsu()) a.ok = true;
    handshakePending = false;
    cancelEvent(handshakeTimer);
    if (lastSessionRsu >= 0 && lastSessionRsu != r->getSrcRsu()) handovers++;
    sessionRsu = r->getSrcRsu();
    lastSessionRsu = sessionRsu;
    updateLook();
    sessions++;
    emit(handshakeLatencySignal, simTime() - r->getReqSentAt());
    double lat = (simTime() - r->getReqSentAt()).dbl();
    handshakeLatencySum += lat;
    if (lat > handshakeLatencyMax) handshakeLatencyMax = lat;
    double tts = (simTime() - handshakeFirstSentAt).dbl(); // including retries
    emit(timeToSessionSignal, simTime() - handshakeFirstSentAt);
    timeToSessionSum += tts;
    if (tts > timeToSessionMax) timeToSessionMax = tts;
    EV_INFO << name << ": session with rsu[" << sessionRsu << "] after "
            << (simTime() - r->getReqSentAt()) * 1000 << " ms (attempt " << handshakeAttempt << ")" << endl;
}

void VeyraVehicleApp::handleSelfMsg(cMessage* msg)
{
    if (msg == readingTimer) {
        sendReading();
        scheduleAt(simTime() + currentReadingInterval(), readingTimer);
    }
    else if (msg == eventTimer) {
        onEventTimer();
    }
    else if (msg == handshakeTimer) {
        // No reply: the request or the reply was lost on the air, or the
        // gateway refused us. Try again while the RSU is still in range.
        if (handshakePending && targetRsu >= 0 && heardRecently(targetRsu)) {
            sendHandshake();
        }
        else {
            handshakePending = false;
            chooseRsu();
        }
    }
    else {
        DemoBaseApplLayer::handleSelfMsg(msg);
    }
}

void VeyraVehicleApp::sendReading()
{
    // Re-evaluate coverage once a second even if no beacon arrived.
    if (targetRsu >= 0 && !heardRecently(targetRsu)) chooseRsu();
    lyingNow = compromised && simTime() >= createdAt + attackStart;
    if (attackType == "suddenStop" && simTime() < stopAt) lyingNow = false; // still honest until it "stops"
    updateLook();

    // While a handshake is in flight the gateway side may already hold the
    // new session key, so a reading sealed now could fail at the old RSU.
    // Hold readings until the new session is confirmed (break-before-make;
    // sendHandshake() also drops the old session).
    if (handshakePending) {
        readingsDuringHandshake++;
        return;
    }
    if (sessionRsu < 0 || !heardRecently(sessionRsu)) {
        readingsNoSession++;
        return;
    }

    double trueKmh = mobility ? mobility->getSpeed() * 3.6 : 0.0;
    double accel = 0;
    if (lastSpeed >= 0 && simTime() > lastSpeedAt) accel = (trueKmh - lastSpeed) / 3.6 / (simTime() - lastSpeedAt).dbl();
    lastSpeed = trueKmh;
    lastSpeedAt = simTime();

    // What the car will report. Honest values first; an attacker changes them
    // BEFORE the reading is sealed and signed, so the cryptography accepts it.
    double repKmh = trueKmh;
    double repX = curPosition.x;
    double repY = curPosition.y;
    double repAccel = accel;
    double repHeading = mobility ? mobility->getHeading().getRad() * 180.0 / kPi : 0.0;
    // Sensor noise (DS-* configs): every car's sensors are slightly imperfect.
    if (speedNoiseStd > 0) repKmh = std::max(0.0, repKmh + normal(0, speedNoiseStd) * 3.6);
    if (posNoiseStd > 0) {
        repX += normal(0, posNoiseStd);
        repY += normal(0, posNoiseStd);
    }
    if (headingNoiseStd > 0) repHeading += normal(0, headingNoiseStd);
    if (accelNoiseStd > 0) repAccel += normal(0, accelNoiseStd);
    bool lying = false; // this reading carries false data
    if (lyingNow) {
        if (attackType == "fakeSpeed") { // Phase 3 behaviour
            repKmh = fakeSpeedKmh + uniform(0, 20);
            lying = true;
        }
        else if (attackType == "constSpeedOffset") {
            repKmh = std::max(0.0, repKmh + speedOffsetMs * 3.6);
            lying = true;
        }
        else if (attackType == "randomSpeedOffset") {
            repKmh = std::max(0.0, repKmh + randomSign() * uniform(speedOffsetMin, speedOffsetMax) * 3.6);
            lying = true;
        }
        else if (attackType == "constPosOffset") {
            repX += posOffsetX;
            repY += posOffsetY;
            lying = true;
        }
        else if (attackType == "randomPosOffset") {
            double angle = uniform(0, 2 * kPi);
            double size = uniform(posOffsetMin, posOffsetMax);
            repX += size * std::cos(angle);
            repY += size * std::sin(angle);
            lying = true;
        }
        else if (attackType == "suddenStop") { // claims to have stopped where it was at stopAt
            if (!stopped) {
                stopped = true;
                stopX = curPosition.x;
                stopY = curPosition.y;
            }
            repKmh = 0;
            repX = stopX;
            repY = stopY;
            lying = true;
        }
        else if (attackType == "zeroSpeed") {
            repKmh = 0;
            lying = true;
        }
        else if (attackType == "feignedBraking") {
            if (uniform(0, 1) < feignedBrakingProb) {
                repAccel = -uniform(feignedBrakingMin, feignedBrakingMax);
                lying = true;
            }
        }
        else if (attackType == "dataReplay") { // another car's reading, sent as our own
            if (haveVictimReading && simTime() - victimLast.at > replayVictimTimeout) {
                victim.clear();
                haveVictimReading = false;
            }
            if (haveVictimReading) {
                repKmh = victimLast.speedKmh;
                repX = victimLast.x;
                repY = victimLast.y;
                repAccel = victimLast.accel;
                repHeading = victimLast.heading;
                readingsReplayed++;
                lying = true;
            }
        }
        else if (attackType == "dos") { // true values, but six times too many readings
            lying = true;
        }
    }
    bool inEvent = !eventName.empty() && simTime() >= eventAt && simTime() <= eventLabelUntil;

    auto* m = new VeyraReading("Reading");
    populateWSM(m);
    m->setByteLength(readingBytes);
    m->setVehicle(name.c_str());
    m->setDstRsu(sessionRsu);
    m->setMode(lying ? "compromised" : "normal");
    m->setTruth(lying ? "malicious" : "honest");
    m->setSpeedKmh(repKmh);
    m->setTrueSpeedKmh(trueKmh);
    m->setX(repX);
    m->setY(repY);
    m->setAccel(repAccel);
    m->setHeading(repHeading);
    m->setSentAt(simTime());
    m->setSeq(++seq);
    m->setAttackType(compromised ? attackType.c_str() : "none");
    m->setHonestEvent(inEvent ? eventName.c_str() : "");
    sendDown(m);

    readingsSent++;
    if (lying) falseReadingsSent++;
    emit(readingSentSignal, 1L);
}

// dos attackers send dosFactor readings per readingInterval once they attack.
simtime_t VeyraVehicleApp::currentReadingInterval() const
{
    if (lyingNow && attackType == "dos") return readingInterval / dosFactor;
    return readingInterval;
}

// dataReplay: remember the latest honest reading of one other car (the victim).
void VeyraVehicleApp::captureForReplay(const VeyraReading* r)
{
    std::string from = r->getVehicle();
    if (from == name || std::string(r->getMode()) != "normal") return;
    if (!victim.empty() && from != victim && haveVictimReading && simTime() - victimLast.at > replayVictimTimeout) {
        victim.clear(); // lost the old victim: take the next car we hear
        haveVictimReading = false;
    }
    if (victim.empty()) victim = from;
    if (from != victim) return;
    victimLast.x = r->getX();
    victimLast.y = r->getY();
    victimLast.speedKmh = r->getSpeedKmh();
    victimLast.accel = r->getAccel();
    victimLast.heading = r->getHeading();
    victimLast.at = simTime();
    haveVictimReading = true;
}

// Honest-but-unusual manoeuvre: SUMO really brakes or stops the car, and the
// car reports the truth. First call starts it, second call ends it.
void VeyraVehicleApp::onEventTimer()
{
    if (!eventActive) {
        try {
            if (!traciVehicle) return;
            double v = mobility ? mobility->getSpeed() : 0.0;
            if (eventName == "hard_brake") {
                traciVehicle->setSpeed(v * 0.2); // SUMO brakes as hard as the car allows
                eventEnd = simTime() + hardBrakeHold;
            }
            else {
                traciVehicle->setSpeed(0); // stall
                eventEnd = simTime() + stallDuration;
            }
        }
        catch (const cRuntimeError& e) {
            EV_WARN << name << ": could not start " << eventName << ": " << e.what() << endl;
            return;
        }
        eventActive = true;
        eventsDone++;
        eventLabelUntil = SimTime::getMaxTime();
        EV_INFO << name << ": honest " << eventName << " until " << eventEnd << endl;
        scheduleAt(eventEnd, eventTimer);
    }
    else {
        eventActive = false;
        eventLabelUntil = simTime() + 5; // label the recovery too
        try {
            if (traciVehicle) traciVehicle->setSpeed(-1); // back to SUMO's car-following model
        }
        catch (const cRuntimeError& e) {
            EV_WARN << name << ": could not end " << eventName << ": " << e.what() << endl;
        }
    }
}

// Colour = which RSU the car has a session with (grey: none), red once the
// compromised car starts lying. Only sent to SUMO when sumoGui is on.
void VeyraVehicleApp::updateLook()
{
    int state = lyingNow ? 100 : sessionRsu;
    if (state == lookState) return;
    lookState = state;
    getParentModule()->getDisplayString().setTagArg("i", 1, lyingNow ? "red" : gui::displayColor(sessionRsu));

    if (!guiOn || !traciVehicle) return;
    try {
        traciVehicle->setColor(lyingNow ? gui::attackerColor() : sessionRsu >= 0 ? gui::rsuColor(sessionRsu) : gui::noSessionColor());
    }
    catch (const cRuntimeError& e) {
        EV_WARN << "could not colour " << name << " in SUMO: " << e.what() << endl;
    }

    // Camera: the compromised car takes it; until it appears, the first car.
    if (!gui::follow(this) || !gui::viewAvailable()) return;
    bool take = (compromised && !gui::followingCompromised) || gui::followedVehicle.empty();
    if (!take) return;
    try {
        auto view = traci->guiView("View #0");
        view.trackVehicle(name);
        view.setZoom(gui::zoom(this));
        gui::followedVehicle = name;
        gui::followingCompromised = compromised;
        std::printf("[veyra] t=%.1fs sumo-gui now following %s%s\n", simTime().dbl(), name.c_str(),
                compromised ? " (the compromised car)" : "");
        std::fflush(stdout);
    }
    catch (const cRuntimeError& e) {
        gui::viewFailed(e.what());
    }
}

} // namespace veyra
