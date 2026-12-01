// [CHOSEN, not recovered] OpenBF2 extension, not part of retail BF2. See HudAps.h.
#include "HudAps.h"
#if !DEDICATED
#include "../Core/Ids.h"
#include "../Game/HudInformationLayer.h"
#include "../Game/Objects/ActiveProtectionCompTemplate.h"
#include "../Game/Objects/IObject.h"
#include "../Game/Objects/IPlayer.h"
#include "../Game/Objects/ObjectLayoutAccess.h"
#include "../Math/Mat4.h"
#include "../Scene/Object/ObjectTypes/Game/IPlayerControlObject.h"
#include "../Scene/Object/PlayerManager.h"
#include "../Sound/BfSound.h"
#include <cmath>
#include <cstdio>
#include <algorithm>
#include <cstring>
#include <string>
#include <vector>

namespace dice { namespace hfe {
extern IBase* g_hudInformationLayer;
namespace hud {

HudAps* hudAps = 0;

namespace {
const float kPi = 3.14159265f;
// The hull icon's centre on the 800x600 HUD canvas (VehicleTurretBase in HudElementsVehicleBasic.con as
// modding/aps/build_aps.py lays it out: ICON_CENTRE) and how far from it the charge digit stands.
const float kIconCenterX = 410.0f;
const float kIconCenterY = 576.0f;
const float kDigitRadius = 20.0f;

const char kEmpty[] = "";
const int kArcTextures = 36;                 // 10..360 degrees
std::string g_arcTextureNames[kArcTextures];

struct Rgb { float r, g, b; };
const Rgb kReady = { 0.30f, 0.85f, 0.30f };
const Rgb kTracking = { 1.0f, 0.55f, 0.0f };
const Rgb kReloading = { 0.949f, 0.184f, 0.184f };
const Rgb kEmptyArc = { 0.384f, 0.376f, 0.321f };      // the empty health bar
const Rgb kDigit = { 0.8275f, 0.8235f, 0.702f };       // the magazine count's colours
const Rgb kDigitEmpty = { 0.949f, 0.184f, 0.184f };

const char* const kTrackSound = "HUD_APS_Track";
const char* const kFireSound = "HUD_APS_Fire";
const char* const kReadySound = "HUD_APS_Ready";

void playSound(const char* name)
{
    if (g_bfSound)
        g_bfSound->playSound(std::string(name));
}

world::IPlayerControlObject* findControlObject(world::IObject* object)
{
    for (world::IObject* node = object; node; node = world::object_detail::LayoutAccess::parent(node))
    {
        if (void* const pco = node->queryInterface(world::IID_IPlayerControlObject))
            return static_cast<world::IPlayerControlObject*>(pco);
    }
    return 0;
}

float yawOf(const Mat4& m)
{
    return std::atan2(m.m[8], m.m[10]);
}

float wrap(float angle)
{
    while (angle > kPi)
        angle -= 2.0f * kPi;
    while (angle < -kPi)
        angle += 2.0f * kPi;
    return angle;
}

// Replaces a published string with a new allocation when the text changes, as the stock HUD
// providers do, so the nodes see the change.
// Draw order of the arcs: the later slot draws on top, so where arcs overlap ready (green) covers
// tracking (orange), which covers reloading (red), which covers empty (dark).
int drawPriority(const world::ActiveProtectionComp* module)
{
    switch (module->getState())
    {
    case world::ApsReady:     return 3;
    case world::ApsTracking:  return 2;
    case world::ApsReloading: return 1;
    default:                  return 0;
    }
}

bool drawnBefore(const world::ActiveProtectionComp* a, const world::ActiveProtectionComp* b)
{
    return drawPriority(a) < drawPriority(b);
}

void publish(const char** destination, const char* text)
{
    if (std::strcmp(*destination, text) == 0)
        return;
    if (*destination != kEmpty)
        ::operator delete(const_cast<char*>(*destination));
    const size_t bytes = std::strlen(text) + 1;
    char* copy = static_cast<char*>(::operator new(bytes));
    std::memcpy(copy, text, bytes);
    *destination = copy;
}
} // namespace

HudAps::HudAps() : m_show(false), m_trackingTone(false)
{
    for (int i = 0; i < kArcTextures; ++i)
    {
        char name[96];
        std::snprintf(name, sizeof(name), "Ingame\\Vehicles\\Icons\\Hud\\Navigation\\apsArc_%d.tga", (i + 1) * 10);
        g_arcTextureNames[i] = name;
    }
    for (int i = 0; i < kSlots; ++i)
    {
        m_arcShow[i] = false;
        m_arcAngle[i] = 0.0f;
        m_arcTexture[i] = kEmpty;
        m_arcRed[i] = m_arcGreen[i] = m_arcBlue[i] = 1.0f;
        m_chargeString[i] = kEmpty;
        m_chargeRed[i] = kDigit.r;
        m_chargeGreen[i] = kDigit.g;
        m_chargeBlue[i] = kDigit.b;
        m_chargeX[i] = static_cast<int>(kIconCenterX);
        m_chargeY[i] = static_cast<int>(kIconCenterY);
        m_lastModule[i] = 0;
        m_lastState[i] = 0;
        m_lastCharges[i] = 0;
    }
}

void HudAps::registerData()
{
    HudInformationLayer* const layer = static_cast<HudInformationLayer*>(g_hudInformationLayer);
    layer->registerBool("ApsShow", &m_show);
    for (int i = 0; i < kSlots; ++i)
    {
        char name[64];
#define APS_NAME(pattern) (std::snprintf(name, sizeof(name), pattern, i), std::string(name))
        layer->registerBool(APS_NAME("ApsArc%dShow"), &m_arcShow[i]);
        layer->registerFloat(APS_NAME("ApsArc%dAngle"), &m_arcAngle[i]);
        layer->registerString(APS_NAME("ApsArc%dTexture"), &m_arcTexture[i]);
        layer->registerFloat(APS_NAME("ApsArc%dRed"), &m_arcRed[i]);
        layer->registerFloat(APS_NAME("ApsArc%dGreen"), &m_arcGreen[i]);
        layer->registerFloat(APS_NAME("ApsArc%dBlue"), &m_arcBlue[i]);
        layer->registerString(APS_NAME("ApsCharge%dString"), &m_chargeString[i]);
        layer->registerFloat(APS_NAME("ApsCharge%dRed"), &m_chargeRed[i]);
        layer->registerFloat(APS_NAME("ApsCharge%dGreen"), &m_chargeGreen[i]);
        layer->registerFloat(APS_NAME("ApsCharge%dBlue"), &m_chargeBlue[i]);
        layer->registerInt(APS_NAME("ApsCharge%dPosX"), &m_chargeX[i]);
        layer->registerInt(APS_NAME("ApsCharge%dPosY"), &m_chargeY[i]);
#undef APS_NAME
    }
}

void HudAps::hideAll()
{
    m_show = false;
    for (int i = 0; i < kSlots; ++i)
        m_arcShow[i] = false;
}

void HudAps::setTrackingTone(bool on)
{
    if (on == m_trackingTone)
        return;
    m_trackingTone = on;
    if (!g_bfSound)
        return;
    if (on)
        g_bfSound->playSound(std::string(kTrackSound));
    else
        g_bfSound->stopSound(std::string(kTrackSound));
}

void HudAps::update(float)
{
    hideAll();
    std::vector<world::ActiveProtectionComp*> modules;
    world::IPlayer* const local = world::playerManager->getLocalHumanPlayer();
    world::IObject* const vehicle = local && local->getIsAlive() ? local->getVehicle() : 0;
    if (vehicle)
        world::aps::collectModules(world::getRootParent(vehicle), modules);

    // The crew's sounds: what changed since the last frame, per module.
    bool tracking = false;
    for (int i = 0; i < kSlots; ++i)
    {
        world::ActiveProtectionComp* const module = i < static_cast<int>(modules.size()) ? modules[i] : 0;
        const int state = module ? module->getState() : 0;
        const int charges = module ? module->getCharges() : 0;
        if (module && module == m_lastModule[i])
        {
            if (state == world::ApsReloading && m_lastState[i] != world::ApsReloading && charges < m_lastCharges[i])
                playSound(kFireSound);
            else if (state == world::ApsReady && m_lastState[i] == world::ApsReloading)
                playSound(kReadySound);
        }
        if (state == world::ApsTracking)
            tracking = true;
        m_lastModule[i] = module;
        m_lastState[i] = state;
        m_lastCharges[i] = charges;
    }
    setTrackingTone(tracking);
    if (modules.empty())
        return;

    // The panel's barrel is the seat's active weapon, as VehicleTurretAngle measures it.
    world::IPlayerControlObject* const seat = findControlObject(vehicle);
    world::IObject* const weapon = seat ? seat->getActiveWeapon(0) : 0;
    const float gunYaw = yawOf((weapon ? weapon : world::getRootParent(vehicle))->getAbsoluteTransformation());

    // The slots are the script's ApsArc0..3 in creation order: fill them in draw order.
    if (static_cast<int>(modules.size()) > kSlots)
        modules.resize(kSlots);
    std::stable_sort(modules.begin(), modules.end(), drawnBefore);

    for (int i = 0; i < static_cast<int>(modules.size()); ++i)
    {
        world::ActiveProtectionComp* const module = modules[i];
        world::IObject* const object = module->getObject();
        if (!object)
            continue;
        const float facing = wrap(yawOf(object->getAbsoluteTransformation()) - gunYaw);
        m_arcAngle[i] = -facing;

        int step = static_cast<int>(module->getModuleTemplate()->getHorizontalArc() / 10.0f + 0.5f);
        step = step < 1 ? 1 : (step > kArcTextures ? kArcTextures : step);
        m_arcTexture[i] = g_arcTextureNames[step - 1].c_str();

        const Rgb* colour = &kReady;
        switch (module->getState())
        {
        case world::ApsTracking:  colour = &kTracking; break;
        case world::ApsReloading: colour = &kReloading; break;
        case world::ApsEmpty:     colour = &kEmptyArc; break;
        default: break;
        }
        m_arcRed[i] = colour->r;
        m_arcGreen[i] = colour->g;
        m_arcBlue[i] = colour->b;

        const int charges = module->getCharges();
        char text[8];
        std::snprintf(text, sizeof(text), "%d", charges < 0 ? 0 : charges);
        publish(&m_chargeString[i], text);
        const Rgb& digit = charges > 0 ? kDigit : kDigitEmpty;
        m_chargeRed[i] = digit.r;
        m_chargeGreen[i] = digit.g;
        m_chargeBlue[i] = digit.b;
        m_chargeX[i] = static_cast<int>(kIconCenterX + kDigitRadius * std::sin(facing) + 0.5f);
        m_chargeY[i] = static_cast<int>(kIconCenterY - kDigitRadius * std::cos(facing) + 0.5f);

        m_arcShow[i] = true;
        m_show = true;
    }
}

} } }
#endif
