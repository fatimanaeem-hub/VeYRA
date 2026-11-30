//
// VEYRA - optional visuals in sumo-gui (and colours in Qtenv).
//
// Off by default, so measurement runs send nothing extra to SUMO.
// Switched on by the network parameter sumoGui (omnetpp.ini [Config Gui]):
//   * cars coloured by the RSU they have a session with, grey without one,
//     the compromised car red once it starts lying
//   * markers for the RSUs and the attacker
//   * the sumo-gui camera follows the compromised car
//

#pragma once

#include <string>

#include <omnetpp.h>

#include "veins/modules/mobility/traci/TraCIColor.h"

namespace veyra {
namespace gui {

// Colour used for rsu[i]; grey = no session, red = compromised.
veins::TraCIColor rsuColor(int rsu);
veins::TraCIColor noSessionColor();
veins::TraCIColor attackerColor();
const char* displayColor(int rsu); // the same colours for Qtenv display strings

bool enabled(omnetpp::cComponent* c); // network parameter sumoGui
double zoom(omnetpp::cComponent* c); // network parameter sumoGuiZoom
bool follow(omnetpp::cComponent* c); // network parameter sumoGuiFollow

// sumo-gui view commands fail when SUMO runs without its GUI (sumo.exe).
// The first failure prints one hint and switches view commands off.
bool viewAvailable();
void viewFailed(const char* what);

// Called by rsu[0] when a run starts (Qtenv can run several in one process).
void resetForNewRun();

// Which car the camera follows; the compromised car takes priority.
extern std::string followedVehicle;
extern bool followingCompromised;

} // namespace gui
} // namespace veyra
