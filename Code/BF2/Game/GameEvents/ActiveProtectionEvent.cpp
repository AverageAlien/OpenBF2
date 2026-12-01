// [CHOSEN, not recovered] OpenBF2 active protection event. See ActiveProtectionEvent.h.

#include "ActiveProtectionEvent.h"

#include "../Objects/ActiveProtectionCompTemplate.h"
#include "../Objects/IObject.h"
#include "../../IO/BitStream.h"
#include "../../IO/Network/NetworkManager.h"

namespace dice {
namespace hfe {
namespace io { extern NetworkManager* networkManager; }

ActiveProtectionEvent::ActiveProtectionEvent(unsigned short vehicleNetId, int moduleIndex, int state, int charges,
                                             bool fired, const Vec3& at, unsigned int projectileTemplateHash)
    : GameEvent()
    , m_vehicleNetId(vehicleNetId)
    , m_moduleIndex(static_cast<unsigned char>(moduleIndex))
    , m_state(static_cast<unsigned char>(state))
    , m_charges(static_cast<unsigned char>(charges < 0 ? 0 : (charges > 255 ? 255 : charges)))
    , m_fired(fired)
    , m_projectileTemplateHash(projectileTemplateHash)
{
    m_at[0] = at.x;
    m_at[1] = at.y;
    m_at[2] = at.z;
}

ActiveProtectionEvent::ActiveProtectionEvent()
    : m_vehicleNetId(0)
    , m_moduleIndex(0)
    , m_state(0)
    , m_charges(0)
    , m_fired(false)
    , m_projectileTemplateHash(0)
{
    m_at[0] = m_at[1] = m_at[2] = 0.0f;
}

int ActiveProtectionEvent::getType() const
{
    return kType;
}

void ActiveProtectionEvent::executeClient()
{
    world::IObject* vehicle = io::networkManager->getObject(m_vehicleNetId);
    if (!vehicle)
        return;
    Vec3 at;
    at.x = m_at[0];
    at.y = m_at[1];
    at.z = m_at[2];
    world::aps::applyEvent(vehicle, m_moduleIndex, m_state, m_charges, m_fired, at, m_projectileTemplateHash);
}

bool ActiveProtectionEvent::executeServer(int)
{
    return false;
}

bool ActiveProtectionEvent::deSerialize(io::BitStream* stream)
{
    int value = 0;
    stream->readBits(&value, 16);
    m_vehicleNetId = static_cast<unsigned short>(value);
    value = 0;
    stream->readBits(&value, 3);
    m_moduleIndex = static_cast<unsigned char>(value);
    value = 0;
    stream->readBits(&value, 2);
    m_state = static_cast<unsigned char>(value);
    value = 0;
    stream->readBits(&value, 8);
    m_charges = static_cast<unsigned char>(value);
    value = 0;
    stream->readBits(&value, 1);
    m_fired = value == 1;
    if (m_fired)
    {
        for (int i = 0; i < 3; ++i)
            stream->readBits(&m_at[i], 32);
        stream->readBits(&m_projectileTemplateHash, 32);
    }
    if (!stream->hasError())
        return true;
    stream->clearError();
    return false;
}

bool ActiveProtectionEvent::serialize(io::BitStream* stream)
{
    int type = getType();
    stream->writeBits(&type, gameEventTypeIdBitCount());
    int value = m_vehicleNetId;
    stream->writeBits(&value, 16);
    value = m_moduleIndex;
    stream->writeBits(&value, 3);
    value = m_state;
    stream->writeBits(&value, 2);
    value = m_charges;
    stream->writeBits(&value, 8);
    value = m_fired ? 1 : 0;
    stream->writeBits(&value, 1);
    if (m_fired)
    {
        for (int i = 0; i < 3; ++i)
            stream->writeBits(&m_at[i], 32);
        stream->writeBits(&m_projectileTemplateHash, 32);
    }
    if (!stream->hasError())
        return true;
    stream->clearError();
    return false;
}

} // namespace hfe
} // namespace dice
