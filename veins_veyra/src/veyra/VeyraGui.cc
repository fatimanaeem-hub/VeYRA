//
// VEYRA - optional visuals in sumo-gui. See VeyraGui.h.
//

#include "veyra/VeyraGui.h"

#include <cstdio>

using namespace omnetpp;

namespace veyra {
namespace gui {

std::string followedVehicle;
bool followingCompromised = false;
static bool viewOk = true;

veins::TraCIColor rsuColor(int rsu)
{
    switch (rsu % 3) {
    case 0: return veins::TraCIColor(31, 119, 180, 255); // blue
    case 1: return veins::TraCIColor(44, 160, 44, 255); // green
    default: return veins::TraCIColor(255, 140, 0, 255); // orange
    }
}

veins::TraCIColor noSessionColor()
{
    return veins::TraCIColor(160, 160, 160, 255);
}

veins::TraCIColor attackerColor()
{
    return veins::TraCIColor(220, 0, 0, 255);
}

const char* displayColor(int rsu)
{
    if (rsu < 0) return "grey";
    switch (rsu % 3) {
    case 0: return "blue";
    case 1: return "green";
    default: return "orange";
    }
}

static cModule* net(cComponent* c)
{
    return c->getSimulation()->getSystemModule();
}

bool enabled(cComponent* c)
{
    cModule* n = net(c);
    return n->hasPar("sumoGui") && n->par("sumoGui").boolValue();
}

double zoom(cComponent* c)
{
    cModule* n = net(c);
    return n->hasPar("sumoGuiZoom") ? n->par("sumoGuiZoom").doubleValue() : 1000.0;
}

bool follow(cComponent* c)
{
    cModule* n = net(c);
    return !n->hasPar("sumoGuiFollow") || n->par("sumoGuiFollow").boolValue();
}

void resetForNewRun()
{
    followedVehicle.clear();
    followingCompromised = false;
    viewOk = true;
}

bool viewAvailable()
{
    return viewOk;
}

void viewFailed(const char* what)
{
    if (!viewOk) return;
    viewOk = false;
    std::printf("[veyra] sumo-gui view command failed (%s). Is SUMO running without its GUI? "
                "Start veins_launchd with sumo-gui.exe to watch; colours and markers still work.\n",
            what);
    std::fflush(stdout);
}

} // namespace gui
} // namespace veyra
