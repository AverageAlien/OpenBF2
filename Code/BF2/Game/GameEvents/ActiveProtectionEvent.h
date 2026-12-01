// [CHOSEN, not recovered] OpenBF2 active protection: a module's state, charges and firings, from the
// server to the clients. No shipped image has it; id 70 sits above the retail ids (highest 69), so the
// seven-bit event type field stays as it is. A retail client does not know the event.

#ifndef GAME_GAMEEVENTS_ACTIVEPROTECTIONEVENT_H
#define GAME_GAMEEVENTS_ACTIVEPROTECTIONEVENT_H

#include "../Common/GameEvent.h"
#include "../../Math/Vec3.h"

namespace dice {
namespace hfe {

class ActiveProtectionEvent : public GameEvent
{
public:
    static const int kType = 70;
    static const int kMaxModuleIndex = 7;       // three bits

    // vehicleNetId: the vehicle's network id; moduleIndex: the module in tree order
    // (world::aps::collectModules). With `fired`, `at` and the hash of the round's template name say
    // where the module detonated it.
    ActiveProtectionEvent(unsigned short vehicleNetId, int moduleIndex, int state, int charges, bool fired,
                          const Vec3& at, unsigned int projectileTemplateHash);
    ActiveProtectionEvent();                    // the maker's form
    virtual ~ActiveProtectionEvent() {}

    virtual int  getType() const;
    virtual void executeClient();
    virtual bool executeServer(int connectionId);   // never sent to the server: refused
    virtual bool deSerialize(io::BitStream* stream);
    virtual bool serialize(io::BitStream* stream);

private:
    unsigned short m_vehicleNetId;
    unsigned char  m_moduleIndex;
    unsigned char  m_state;
    unsigned char  m_charges;
    bool           m_fired;
    float          m_at[3];
    unsigned int   m_projectileTemplateHash;
};

} // namespace hfe
} // namespace dice

#endif // GAME_GAMEEVENTS_ACTIVEPROTECTIONEVENT_H
