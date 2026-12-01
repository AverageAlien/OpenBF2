// [CHOSEN, not recovered] OpenBF2 extension, not part of retail BF2: the active protection HUD.
// Publishes, for up to kSlots modules of the local player's vehicle (Game/Objects/
// ActiveProtectionCompTemplate.h), the HUD variables the turret-direction panel draws them with:
//   ApsShow                        any module
//   ApsArc<n>Show                  slot n holds a module; the slots are filled in draw order (empty,
//                                  reloading, tracking, ready), so a ready arc is drawn over the others
//   ApsArc<n>Angle                 picture rotation (radians, counter-clockwise) of its arc: the panel's
//                                  barrel always points up, so this is the gun's facing minus the module's
//   ApsArc<n>Texture               the arc texture for its horizontal arc, in 10-degree steps
//   ApsArc<n>Red/Green/Blue        its state: ready, tracking, reloading, empty
//   ApsCharge<n>String             its charges
//   ApsCharge<n>Red/Green/Blue     red at 0, like the magazine count
//   ApsCharge<n>PosX/PosY          where the digit stands: outside the hull icon in the arc's middle
// It also plays the crew's sounds (Common/Sound/ModGameSounds.con, modding/aps/build_aps.py): HUD_APS_Track
// loops while any module tracks, HUD_APS_Fire when a module fires, HUD_APS_Ready when it has reloaded.
#ifndef MENU_HUDAPS_H
#define MENU_HUDAPS_H
#include "../Core/BuildConfig.h"
#if !DEDICATED
namespace dice { namespace hfe {
namespace hud {

class HudAps
{
public:
    static const int kSlots = 4;

    HudAps();
    void registerData();
    void update(float delta);

private:
    void hideAll();
    void setTrackingTone(bool on);

    bool m_show;
    bool m_arcShow[kSlots];
    float m_arcAngle[kSlots];
    const char* m_arcTexture[kSlots];
    float m_arcRed[kSlots];
    float m_arcGreen[kSlots];
    float m_arcBlue[kSlots];
    const char* m_chargeString[kSlots];
    float m_chargeRed[kSlots];
    float m_chargeGreen[kSlots];
    float m_chargeBlue[kSlots];
    int m_chargeX[kSlots];
    int m_chargeY[kSlots];

    // The last frame's module per slot and its state and charges, to hear the changes.
    const void* m_lastModule[kSlots];
    int m_lastState[kSlots];
    int m_lastCharges[kSlots];
    bool m_trackingTone;
};

extern HudAps* hudAps;

} } }
#endif
#endif
