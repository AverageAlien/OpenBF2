// [CHOSEN, not recovered] OpenBF2 active protection system. See ActiveProtectionCompTemplate.h.

#include "ActiveProtectionCompTemplate.h"

#include "IObject.h"
#include "IPlayer.h"
#include "Projectiles/GenericProjectile.h"
#include "Projectiles/GenericProjectileTemplate.h"
#include "../IGame.h"
#include "../IGameLogic.h"
#include "../GameEvents/ActiveProtectionEvent.h"
#include "../../Core/ConsoleObjectMacro.h"
#include "../../Core/Ids.h"
#include "../../Core/System.h"
#include "../Main/Game.h"
#include "../../Scene/Object/ObjectTypes/Base/ObjectTemplateManager.h"
#include "../../IO/Network/INetworkable.h"
#include "../../IO/Stream/IStream.h"
#include "../../Math/LocalBoundingBox.h"
#include "../../Physics/PhysicsType.h"
#include "../../Scene/Object/ObjectTemplateUtil.h"
#include "../../Scene/Object/ObjectTypes/Game/IPlayerControlObject.h"

#include <cctype>
#include <cmath>
#include <cstdio>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace dice {
namespace hfe {
namespace world {

namespace {

const float kRadToDeg = 57.29578f;
const float kTickSeconds = 1.0f / 30.0f;
// How far ahead a path is checked against the vehicle's box.
const float kMaxPredictionSeconds = 3.0f;
// How far from the reported firing position a client looks for its own copy of the round.
const float kClientMatchDistance = 10.0f;

struct ThreatEntry
{
    GenericProjectile* projectile;
    bool needsSpeed;                    // automatic rule without guidance or engine
    ActiveProtectionComp* claimedBy;
    IObject* detectedBy;                // the vehicle whose reaction time runs for it
    double detectedAt;                  // world time its first module took it
};

std::vector<ThreatEntry>& threats()
{
    static std::vector<ThreatEntry> list;
    return list;
}

ThreatEntry* findThreat(GenericProjectile* projectile)
{
    std::vector<ThreatEntry>& list = threats();
    for (size_t i = 0; i < list.size(); ++i)
        if (list[i].projectile == projectile)
            return &list[i];
    return 0;
}

float dot(const Vec3& a, const Vec3& b)
{
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

Vec3 makeVec(float x, float y, float z)
{
    Vec3 v;
    v.x = x;
    v.y = y;
    v.z = z;
    return v;
}

Vec3 sub(const Vec3& a, const Vec3& b)
{
    return makeVec(a.x - b.x, a.y - b.y, a.z - b.z);
}

Vec3 cross(const Vec3& a, const Vec3& b)
{
    return makeVec(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}

// `v` scaled to length 1; false (and `v` unchanged) when it is too short to have a direction.
bool normalise(Vec3& v)
{
    const float length = std::sqrt(dot(v, v));
    if (length < 1e-4f)
        return false;
    v = makeVec(v.x / length, v.y / length, v.z / length);
    return true;
}

const char* stateName(ApsModuleState state)
{
    switch (state)
    {
    case ApsReady:     return "ready";
    case ApsTracking:  return "tracking";
    case ApsReloading: return "reloading";
    case ApsEmpty:     return "empty";
    }
    return "?";
}

std::string format(const char* pattern, double a, double b = 0.0)
{
    char text[160];
    std::snprintf(text, sizeof(text), pattern, a, b);
    return text;
}

// The crew's team when anyone sits in the vehicle; false when it is empty.
bool crewTeam(IObject* root, int& team)
{
    IPlayerControlObject* rootPco =
        static_cast<IPlayerControlObject*>(root->queryInterface(IID_IPlayerControlObject));
    if (!rootPco)
        return false;
    IPlayer* player = rootPco->isOccupied() ? rootPco->getOccupingPlayer() : 0;
    std::map<int, IPlayerControlObject*>* pcos = rootPco->getPcos();
    if (!player && pcos)
    {
        for (std::map<int, IPlayerControlObject*>::iterator it = pcos->begin(); it != pcos->end(); ++it)
        {
            if (it->second && it->second->isOccupied() && it->second->getOccupingPlayer())
            {
                player = it->second->getOccupingPlayer();
                break;
            }
        }
    }
    if (!player)
        return false;
    team = player->getTeam();
    return true;
}

// Time until the straight path from `position` along `velocity` enters the vehicle's local box grown
// by `margin`; 0 when already inside. False when the path misses it within kMaxPredictionSeconds.
bool timeToEnterBox(IObject* root, const Vec3& position, const Vec3& velocity, float margin, float& time)
{
    const Mat4& m = root->getAbsoluteTransformation();
    const Vec3 right = makeVec(m.m[0], m.m[1], m.m[2]);
    const Vec3 up = makeVec(m.m[4], m.m[5], m.m[6]);
    const Vec3 forward = makeVec(m.m[8], m.m[9], m.m[10]);
    const Vec3 offset = sub(position, makeVec(m.m[12], m.m[13], m.m[14]));
    const float p[3] = { dot(offset, right), dot(offset, up), dot(offset, forward) };
    const float v[3] = { dot(velocity, right), dot(velocity, up), dot(velocity, forward) };

    float lo[3] = { -3.0f, 0.0f, -4.0f };
    float hi[3] = { 3.0f, 3.0f, 4.0f };
    LocalBoundingBox* box = root->getFullBoundingBox();
    if (box && box->m_max.x > box->m_min.x && box->m_max.y > box->m_min.y && box->m_max.z > box->m_min.z)
    {
        lo[0] = box->m_min.x; lo[1] = box->m_min.y; lo[2] = box->m_min.z;
        hi[0] = box->m_max.x; hi[1] = box->m_max.y; hi[2] = box->m_max.z;
    }

    float enter = 0.0f;
    float leave = kMaxPredictionSeconds;
    for (int axis = 0; axis < 3; ++axis)
    {
        const float a = lo[axis] - margin;
        const float b = hi[axis] + margin;
        if (std::fabs(v[axis]) < 1e-4f)
        {
            if (p[axis] < a || p[axis] > b)
                return false;
            continue;
        }
        float t0 = (a - p[axis]) / v[axis];
        float t1 = (b - p[axis]) / v[axis];
        if (t0 > t1)
        {
            const float swap = t0;
            t0 = t1;
            t1 = swap;
        }
        if (t0 > enter)
            enter = t0;
        if (t1 < leave)
            leave = t1;
        if (enter > leave)
            return false;
    }
    time = enter;
    return true;
}

// Why `entry` is not a threat the module at `module` may take now; empty when it is. Fills the time
// until the round reaches the vehicle and its speed.
std::string rejectReason(const ThreatEntry& entry, IObject* root, int team, const ActiveProtectionCompTemplate& tpl,
                         const Mat4& module, float& timeToImpact, float& speed)
{
    GenericProjectile* projectile = entry.projectile;
    if (projectile->isSpent() || !projectile->getIsActive())
        return "it hit something or detonated";
    IObject* launcher = projectile->getLauncherVehicle();
    if (launcher && getRootParent(launcher) == root)
        return "fired by this vehicle";
    if (team != 0 && projectile->getTeam() == team)
        return "friendly";
    const Math::Vec3* velocityPtr = projectile->getVelocity();
    if (!velocityPtr)
        return "no velocity";
    const Vec3 velocity = *velocityPtr;
    speed = std::sqrt(dot(velocity, velocity));
    if (speed < tpl.getMinThreatSpeed() || speed > tpl.getMaxThreatSpeed())
        return format("speed %.0f m/s outside the window", speed);
    if (entry.needsSpeed && speed < aps::kApsUnguidedMinSpeed)
        return format("unguided at %.0f m/s", speed);
    const Vec3 position = projectile->getAbsolutePosition();
    const Vec3 offset = sub(position, makeVec(module.m[12], module.m[13], module.m[14]));
    const float distance = std::sqrt(dot(offset, offset));
    if (distance > tpl.getDetectionRange())
        return format("out of range (%.0f m)", distance);
    const float x = offset.x * module.m[0] + offset.y * module.m[1] + offset.z * module.m[2];
    const float y = offset.x * module.m[4] + offset.y * module.m[5] + offset.z * module.m[6];
    const float z = offset.x * module.m[8] + offset.y * module.m[9] + offset.z * module.m[10];
    const float yaw = std::atan2(x, z) * kRadToDeg;
    if (std::fabs(yaw) > tpl.getHorizontalArc() * 0.5f)
        return format("left the arc (%.0f deg off the module's facing)", yaw);
    const float pitch = std::atan2(y, std::sqrt(x * x + z * z)) * kRadToDeg;
    if (pitch < tpl.getVerticalMin() || pitch > tpl.getVerticalMax())
        return format("outside the vertical arc (%.0f deg)", pitch);
    if (!timeToEnterBox(root, position, velocity, tpl.getHitMargin(), timeToImpact))
        return "its path misses the vehicle";
    return std::string();
}

void collectFrom(IObject* object, std::vector<ActiveProtectionComp*>& out)
{
    for (IObject* child = object->getChild(); child; child = child->getSibling())
    {
        ActiveProtectionComp* module = static_cast<ActiveProtectionComp*>(static_cast<IActiveProtectionComp*>(
            child->queryComponent(IID_IActiveProtectionComp, IID_IActiveProtectionComp)));
        if (module)
            out.push_back(module);
        collectFrom(child, out);
    }
}

} // namespace

// ---------------------------------------------------------------------------------------------
// The threat list, events and refills

namespace aps {

void projectileActivated(GenericProjectile* projectile)
{
    const GenericProjectileTemplate* tpl =
        static_cast<const GenericProjectileTemplate*>(projectile->getTemplate());
    if (!tpl || tpl->m_apsThreat == 0)
        return;
    ThreatEntry entry;
    entry.projectile = projectile;
    entry.needsSpeed = false;
    entry.claimedBy = 0;
    entry.detectedBy = 0;
    entry.detectedAt = 0.0;
    if (tpl->m_apsThreat < 0)
    {
        if (!projectile->hasExplosion() || projectile->getExplosionRadius() <= 0.0f)
            return;
        if (tpl->getComponentFromClassID(CID_PreDestinedFollowCompTemplate))
            return;
        if (!projectile->isPropelledOrGuided())
        {
            if (tpl->m_physicsType != PhysicsType_Point || tpl->m_projectileDamage < kApsUnguidedMinDamage)
                return;
            entry.needsSpeed = true;
        }
    }
    if (!findThreat(projectile))
        threats().push_back(entry);
}

void projectileReset(GenericProjectile* projectile)
{
    std::vector<ThreatEntry>& list = threats();
    for (size_t i = 0; i < list.size(); ++i)
    {
        if (list[i].projectile == projectile)
        {
            list[i] = list.back();
            list.pop_back();
            return;
        }
    }
}

void collectModules(IObject* vehicle, std::vector<ActiveProtectionComp*>& out)
{
    out.clear();
    if (vehicle)
        collectFrom(vehicle, out);
}

unsigned int templateNameHash(const std::string& name)
{
    unsigned int hash = 2166136261u;
    for (size_t i = 0; i < name.size(); ++i)
    {
        hash ^= static_cast<unsigned int>(std::tolower(static_cast<unsigned char>(name[i])));
        hash *= 16777619u;
    }
    return hash;
}

bool refillVehicle(IObject* part, float fraction)
{
    if (!part || !gameLogic || !gameLogic->isServer() || fraction <= 0.0f)
        return false;
    std::vector<ActiveProtectionComp*> modules;
    collectModules(getRootParent(part), modules);
    bool added = false;
    for (size_t i = 0; i < modules.size(); ++i)
        added = modules[i]->refill(fraction) || added;
    return added;
}

void applyEvent(IObject* vehicle, int moduleIndex, int state, int charges, bool fired, const Vec3& at,
                unsigned int projectileTemplateHash)
{
    if (!vehicle || (gameLogic && gameLogic->isServer()))
        return;
    std::vector<ActiveProtectionComp*> modules;
    collectModules(vehicle, modules);
    const bool known = moduleIndex >= 0 && moduleIndex < static_cast<int>(modules.size());
    if (known)
        modules[moduleIndex]->applyRemote(static_cast<ApsModuleState>(state), charges);
    if (!fired)
        return;
    if (known)
        modules[moduleIndex]->playFireEffect(at);

    GenericProjectile* nearest = 0;
    float nearestDistance = kClientMatchDistance;
    std::vector<ThreatEntry>& list = threats();
    for (size_t i = 0; i < list.size(); ++i)
    {
        GenericProjectile* projectile = list[i].projectile;
        if (projectile->isSpent() || projectile->getNetworkable()
            || templateNameHash(projectile->getTemplate()->getName()) != projectileTemplateHash)
            continue;
        const Vec3 offset = sub(projectile->getAbsolutePosition(), at);
        const float distance = std::sqrt(dot(offset, offset));
        if (distance <= nearestDistance)
        {
            nearest = projectile;
            nearestDistance = distance;
        }
    }
    if (nearest)
        nearest->interceptByActiveProtection();
}

} // namespace aps

// ---------------------------------------------------------------------------------------------
// Runtime module

ActiveProtectionComp::ActiveProtectionComp(ActiveProtectionCompTemplate* componentTemplate)
    : m_refCount(1)
    , m_template(componentTemplate)
    , m_object(0)
    , m_state(ApsReady)
    , m_charges(componentTemplate->m_charges)
    , m_timer(0.0f)
    , m_refillProgress(0.0f)
    , m_target(0)
{
    if (m_charges <= 0)
        m_state = ApsEmpty;
}

ActiveProtectionComp::~ActiveProtectionComp()
{
    dropTarget(0);
}

void ActiveProtectionComp::addRef()
{
    ++m_refCount;
}

int ActiveProtectionComp::getRef()
{
    return m_refCount;
}

int ActiveProtectionComp::release()
{
    const int remaining = --m_refCount;
    if (!remaining)
        delete this;
    return remaining;
}

void* ActiveProtectionComp::queryInterface(unsigned int iid) const
{
    if (iid == IID_IBase || iid == IID_IObjectComponent || iid == IID_IActiveProtectionComp)
        return static_cast<IActiveProtectionComp*>(const_cast<ActiveProtectionComp*>(this));
    return 0;
}

unsigned int ActiveProtectionComp::getInterfaceID() const
{
    return IID_IActiveProtectionComp;
}

void ActiveProtectionComp::init(IObject* object)
{
    m_object = object;
}

void ActiveProtectionComp::destroy()
{
    dropTarget(0);
}

void ActiveProtectionComp::setObject(IObject* object)
{
    m_object = object;
}

IObject* ActiveProtectionComp::getObject() const
{
    return m_object;
}

bool ActiveProtectionComp::hasUpdate() const
{
    return true;
}

ApsModuleState ActiveProtectionComp::getState() const
{
    return m_state;
}

int ActiveProtectionComp::getCharges() const
{
    return m_charges;
}

ActiveProtectionCompTemplate* ActiveProtectionComp::getModuleTemplate() const
{
    return m_template;
}

// Releases the claimed threat. With a reason the module goes back to Ready (it was tracking).
void ActiveProtectionComp::dropTarget(const char* reason)
{
    if (!m_target)
        return;
    GenericProjectile* target = m_target;
    ThreatEntry* entry = findThreat(target);
    if (entry && entry->claimedBy == this)
        entry->claimedBy = 0;
    m_target = 0;
    if (reason && m_state == ApsTracking)
    {
        const double tracked = entry ? WorldPref::getWorldTime() - entry->detectedAt : 0.0;
        char text[256];
        std::snprintf(text, sizeof(text), "%s; projectile %u, %.2f s since the vehicle saw it", reason,
                      entry ? target->getObjectId() : 0u, tracked);
        setState(ApsReady, text);
    }
}

// [TEMP] [RETIRE-WHEN: aps-tested] The [APS] stderr lines let the first in-game tests follow each
// module (the run log keeps stderr). Remove them once interception is confirmed and the HUD shows
// the states.
void ActiveProtectionComp::setState(ApsModuleState state, const char* reason, bool send)
{
    if (m_state != state)
    {
        const Vec3 position = m_object ? m_object->getAbsolutePosition() : makeVec(0.0f, 0.0f, 0.0f);
        std::fprintf(stderr, "[APS] module %u (%.1f %.1f %.1f): %s -> %s (%s), charges %d\n",
                     m_object ? m_object->getObjectId() : 0u, position.x, position.y, position.z,
                     stateName(m_state), stateName(state), reason, m_charges);
        std::fflush(stderr);
    }
    const bool changed = m_state != state;
    m_state = state;
    if (send && changed)
        sendEvent(false, makeVec(0.0f, 0.0f, 0.0f), 0);
}

void ActiveProtectionComp::sendEvent(bool fired, const Vec3& at, unsigned int projectileTemplateHash)
{
    if (!m_object || !game || !gameLogic || !gameLogic->isServer())
        return;
    IObject* root = getRootParent(m_object);
    io::INetworkable* networkable = root ? root->getNetworkable() : 0;
    if (!networkable || !networkable->m_networkableId)
        return;
    std::vector<ActiveProtectionComp*> modules;
    aps::collectModules(root, modules);
    int index = -1;
    for (size_t i = 0; i < modules.size(); ++i)
        if (modules[i] == this)
            index = static_cast<int>(i);
    if (index < 0 || index > ActiveProtectionEvent::kMaxModuleIndex)
        return;
    game->sendGameEventToAllConnected(new ActiveProtectionEvent(networkable->m_networkableId, index, m_state,
                                                                m_charges, fired, at, projectileTemplateHash));
}

void ActiveProtectionComp::applyRemote(ApsModuleState state, int charges)
{
    m_charges = charges;
    m_state = state;
}

bool ActiveProtectionComp::refill(float fraction)
{
    const int full = m_template->m_charges;
    if (fraction <= 0.0f || m_charges >= full)
        return false;
    m_refillProgress += fraction * static_cast<float>(full);
    bool added = false;
    while (m_refillProgress >= 1.0f && m_charges < full)
    {
        ++m_charges;
        m_refillProgress -= 1.0f;
        added = true;
    }
    if (m_charges >= full)
        m_refillProgress = 0.0f;
    if (!added)
        return false;
    std::fprintf(stderr, "[APS] module %u refilled to %d charges\n", m_object ? m_object->getObjectId() : 0u, m_charges);
    std::fflush(stderr);
    if (m_state == ApsEmpty)
        setState(ApsReady, "refilled");
    else
        sendEvent(false, makeVec(0.0f, 0.0f, 0.0f), 0);
    return true;
}

#if !DEDICATED
namespace {

// Creates and starts an effect object of the named template at `frame`. False when the template is unknown.
bool startEffect(const std::string& name, const Mat4& frame)
{
    IObjectTemplate* effect = objectTemplateManager ? objectTemplateManager->getTemplate(name) : 0;
    IObject* object = effect ? effect->createObject() : 0;
    if (!object)
        return false;
    object->setAbsoluteTransformation(frame);
    object->init();
    object->handleMessage(static_cast<TemplateMessage>(0), 0, false);
    return true;
}

// The most interceptor effects one firing places along its line.
const int kMaxInterceptorPieces = 32;

} // namespace
#endif

void ActiveProtectionComp::playFireEffect(const Vec3& at)
{
#if !DEDICATED
    if (isDedicated() || !m_object)
        return;
    const ActiveProtectionCompTemplate& tpl = *m_template;
    if (tpl.getFireEffect().empty() && tpl.getInterceptorEffect().empty())
        return;

    // Both effects start at the fire offset (the barrels); their +Z points at the destroyed round, their +Y
    // as close to up as that allows.
    Mat4 frame = m_object->getAbsoluteTransformation();
    const Vec3& offset = tpl.getFireOffset();
    const Vec3 origin = makeVec(
        frame.m[12] + offset.x * frame.m[0] + offset.y * frame.m[4] + offset.z * frame.m[8],
        frame.m[13] + offset.x * frame.m[1] + offset.y * frame.m[5] + offset.z * frame.m[9],
        frame.m[14] + offset.x * frame.m[2] + offset.y * frame.m[6] + offset.z * frame.m[10]);
    Vec3 forward = sub(at, origin);
    const float distance = std::sqrt(dot(forward, forward));
    if (!normalise(forward))
        forward = makeVec(frame.m[8], frame.m[9], frame.m[10]);
    Vec3 right = cross(makeVec(0.0f, 1.0f, 0.0f), forward);
    if (!normalise(right))
        right = makeVec(frame.m[0], frame.m[1], frame.m[2]);
    const Vec3 up = cross(forward, right);
    frame.m[0] = right.x;   frame.m[1] = right.y;   frame.m[2] = right.z;
    frame.m[4] = up.x;      frame.m[5] = up.y;      frame.m[6] = up.z;
    frame.m[8] = forward.x; frame.m[9] = forward.y; frame.m[10] = forward.z;
    frame.m[12] = origin.x; frame.m[13] = origin.y; frame.m[14] = origin.z;

    const bool fired = !tpl.getFireEffect().empty() && startEffect(tpl.getFireEffect(), frame);

    // The interceptor's path: one interceptor effect every `spacing` metres from the barrels to the blast.
    int pieces = 0;
    const float spacing = tpl.getInterceptorSpacing();
    if (!tpl.getInterceptorEffect().empty() && spacing > 0.0f)
    {
        for (float along = spacing; along <= distance && pieces < kMaxInterceptorPieces; along += spacing)
        {
            frame.m[12] = origin.x + forward.x * along;
            frame.m[13] = origin.y + forward.y * along;
            frame.m[14] = origin.z + forward.z * along;
            if (!startEffect(tpl.getInterceptorEffect(), frame))
                break;
            ++pieces;
        }
    }
    std::fprintf(stderr, "[APS] module %u fire effect %s: %s; interceptor %s: %d pieces over %.1f m\n",
                 m_object->getObjectId(), tpl.getFireEffect().c_str(), fired ? "started" : "not started",
                 tpl.getInterceptorEffect().c_str(), pieces, distance);
    std::fflush(stderr);
#else
    (void)at;
#endif
}

void ActiveProtectionComp::handleUpdate(float deltaTime)
{
    if (!m_object || !gameLogic || !gameLogic->isServer())
        return;

    if (m_state == ApsReloading)
    {
        m_timer -= deltaTime;
        if (m_timer > 0.0f)
            return;
        setState(m_charges > 0 ? ApsReady : ApsEmpty, "reloaded");
    }
    if (m_state == ApsEmpty)
        return;

    IObject* root = getRootParent(m_object);
    int team = 0;
    if (!root || !crewTeam(root, team))
    {
        dropTarget("the crew left");
        return;
    }

    const ActiveProtectionCompTemplate& tpl = *m_template;
    // The arcs keep the module's facing but start at the pivot of the part it sits on (the turret's,
    // or the hull's), as the HUD draws them: measured from the module itself, two modules facing apart
    // left a blind strip between them close in, where the intercept happens.
    Mat4 module = m_object->getAbsoluteTransformation();
    if (IObject* parent = m_object->getParent())
    {
        const Mat4& pivot = parent->getAbsoluteTransformation();
        module.m[12] = pivot.m[12];
        module.m[13] = pivot.m[13];
        module.m[14] = pivot.m[14];
    }
    const double now = WorldPref::getWorldTime();

    if (m_state == ApsTracking)
    {
        ThreatEntry* entry = m_target ? findThreat(m_target) : 0;
        if (!entry || entry->claimedBy != this)
        {
            dropTarget("it is gone");
        }
        else
        {
            float timeToImpact = 0.0f;
            float speed = 0.0f;
            const std::string reason = rejectReason(*entry, root, team, tpl, module, timeToImpact, speed);
            if (!reason.empty())
            {
                dropTarget(reason.c_str());
            }
            else
            {
                // Fire once the vehicle has reacted and the round is within the intercept distance, or
                // would pass it before the next tick.
                const bool reacted = entry->detectedBy == root && now - entry->detectedAt >= tpl.getReactionTime();
                if (!reacted || timeToImpact * speed > tpl.getInterceptDistance() + speed * kTickSeconds)
                    return;
                GenericProjectile* target = m_target;
                const Vec3 at = target->getAbsolutePosition();
                const unsigned int hash = aps::templateNameHash(target->getTemplate()->getName());
                std::fprintf(stderr, "[APS] module %u intercepts %s (projectile %u) at (%.1f %.1f %.1f), %.1f m/s, "
                             "%.2f s before impact, %.2f s after the vehicle saw it\n",
                             m_object->getObjectId(), target->getTemplate()->getName().c_str(), target->getObjectId(),
                             at.x, at.y, at.z, speed, timeToImpact, now - entry->detectedAt);
                dropTarget(0);
                --m_charges;
                m_timer = tpl.getReloadTime();
                target->interceptByActiveProtection();
                playFireEffect(at);
                setState(ApsReloading, "fired", false);
                sendEvent(true, at, hash);
                return;
            }
        }
    }

    // Ready: claim the unclaimed threat that would hit first.
    std::vector<ThreatEntry>& list = threats();
    ThreatEntry* best = 0;
    float bestTime = 0.0f;
    for (size_t i = 0; i < list.size(); ++i)
    {
        if (list[i].claimedBy)
            continue;
        float timeToImpact = 0.0f;
        float speed = 0.0f;
        if (!rejectReason(list[i], root, team, tpl, module, timeToImpact, speed).empty())
            continue;
        if (!best || timeToImpact < bestTime)
        {
            best = &list[i];
            bestTime = timeToImpact;
        }
    }
    if (!best)
        return;
    best->claimedBy = this;
    if (best->detectedBy != root)
    {
        best->detectedBy = root;
        best->detectedAt = now;
    }
    m_target = best->projectile;
    char text[200];
    std::snprintf(text, sizeof(text), "%s, projectile %u, %.2f s of the reaction time left",
                  best->projectile->getTemplate()->getName().c_str(), best->projectile->getObjectId(),
                  tpl.getReactionTime() - (now - best->detectedAt));
    setState(ApsTracking, text);
}

// ---------------------------------------------------------------------------------------------
// Template

ActiveProtectionCompTemplate::ActiveProtectionCompTemplate()
    : m_refCount(1)
    , m_horizontalArc(120.0f)
    , m_verticalMin(-20.0f)
    , m_verticalMax(20.0f)
    , m_reactionTime(0.15f)
    , m_minThreatSpeed(50.0f)
    , m_maxThreatSpeed(300.0f)
    , m_reloadTime(5.0f)
    , m_charges(3)
    , m_interceptDistance(3.0f)
    , m_hitMargin(1.0f)
    , m_interceptorSpacing(0.4f)
{
    m_fireOffset.x = 0.0f;
    m_fireOffset.y = 0.0f;
    m_fireOffset.z = 0.0f;
}

ActiveProtectionCompTemplate::~ActiveProtectionCompTemplate()
{
}

void ActiveProtectionCompTemplate::addRef()
{
    ++m_refCount;
}

int ActiveProtectionCompTemplate::getRef()
{
    return m_refCount;
}

int ActiveProtectionCompTemplate::release()
{
    const int remaining = --m_refCount;
    if (!remaining)
        delete this;
    return remaining;
}

void* ActiveProtectionCompTemplate::queryInterface(unsigned int iid) const
{
    ActiveProtectionCompTemplate* self = const_cast<ActiveProtectionCompTemplate*>(this);
    if (iid == IID_IBase || iid == IID_IObjectTemplateComponent || iid == IID_IActiveProtectionCompTemplate)
        return static_cast<IActiveProtectionCompTemplate*>(self);
    if (iid == io::IID_IConsoleSaveable)
        return static_cast<io::IConsoleSaveable*>(self);
    return 0;
}

unsigned int ActiveProtectionCompTemplate::getClassID() const
{
    return CID_ActiveProtectionCompTemplate;
}

unsigned int ActiveProtectionCompTemplate::getInterfaceID()
{
    return IID_IActiveProtectionCompTemplate;
}

IObjectComponent* ActiveProtectionCompTemplate::createComponent()
{
    return new ActiveProtectionComp(this);
}

void ActiveProtectionCompTemplate::objectCreated(IObject*)
{
}

void ActiveProtectionCompTemplate::objectDestroyed(IObject*)
{
}

void ActiveProtectionCompTemplate::setTemplate(IObjectTemplate*)
{
}

void* ActiveProtectionCompTemplate::queryImplementation(unsigned int classId)
{
    return classId == getClassID() ? this : 0;
}

float ActiveProtectionCompTemplate::getDetectionRange() const
{
    return m_interceptDistance + m_maxThreatSpeed * (m_reactionTime + 2.0f * kTickSeconds);
}

bool ActiveProtectionCompTemplate::makeScript(io::IStream* stream)
{
    const ActiveProtectionCompTemplate defaults;
    std::ostringstream script;
#define APS_EMIT(name, member) \
    if (member != defaults.member) script << "ObjectTemplate.activeProtection." name " " << member << std::endl;
    APS_EMIT("horizontalArc", m_horizontalArc)
    APS_EMIT("verticalMin", m_verticalMin)
    APS_EMIT("verticalMax", m_verticalMax)
    APS_EMIT("reactionTime", m_reactionTime)
    APS_EMIT("minThreatSpeed", m_minThreatSpeed)
    APS_EMIT("maxThreatSpeed", m_maxThreatSpeed)
    APS_EMIT("reloadTime", m_reloadTime)
    APS_EMIT("charges", m_charges)
    APS_EMIT("interceptDistance", m_interceptDistance)
    APS_EMIT("hitMargin", m_hitMargin)
    APS_EMIT("fireEffect", m_fireEffect)
    APS_EMIT("interceptorEffect", m_interceptorEffect)
    APS_EMIT("interceptorSpacing", m_interceptorSpacing)
#undef APS_EMIT
    if (m_fireOffset.x != 0.0f || m_fireOffset.y != 0.0f || m_fireOffset.z != 0.0f)
        script << "ObjectTemplate.activeProtection.fireOffset " << m_fireOffset.x << "/" << m_fireOffset.y << "/"
               << m_fireOffset.z << std::endl;
    const std::string text = script.str();
    return stream->write(text.c_str(), static_cast<unsigned int>(text.size())) == text.size();
}

// ---------------------------------------------------------------------------------------------
// Console properties

namespace {
// The list every module registers (see ModuleProjectileComp.cpp: a private tag is never registered).
const char* const kApsConsoleTag = "world.objTemplGame";

ActiveProtectionCompTemplate* activeAps()
{
    return static_cast<ActiveProtectionCompTemplate*>(
        getActiveTemplateComponent(IID_IActiveProtectionCompTemplate, CID_ActiveProtectionCompTemplate));
}
} // namespace

BF2_CONSOLE_OBJECT("ObjectTemplate", 2, 0)

BF2_CONSOLE_PROPERTY(activeProtection.horizontalArc, float, activeAps(), setHorizontalArc, getHorizontalArc, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.verticalMin, float, activeAps(), setVerticalMin, getVerticalMin, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.verticalMax, float, activeAps(), setVerticalMax, getVerticalMax, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.reactionTime, float, activeAps(), setReactionTime, getReactionTime, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.minThreatSpeed, float, activeAps(), setMinThreatSpeed, getMinThreatSpeed, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.maxThreatSpeed, float, activeAps(), setMaxThreatSpeed, getMaxThreatSpeed, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.reloadTime, float, activeAps(), setReloadTime, getReloadTime, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.charges, int, activeAps(), setCharges, getCharges, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.interceptDistance, float, activeAps(), setInterceptDistance, getInterceptDistance, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.hitMargin, float, activeAps(), setHitMargin, getHitMargin, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.fireEffect, std::string, activeAps(), setFireEffect, getFireEffect, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.fireOffset, Vec3, activeAps(), setFireOffset, getFireOffset, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.interceptorEffect, std::string, activeAps(), setInterceptorEffect, getInterceptorEffect, kApsConsoleTag)
BF2_CONSOLE_PROPERTY(activeProtection.interceptorSpacing, float, activeAps(), setInterceptorSpacing, getInterceptorSpacing, kApsConsoleTag)

} // namespace world
} // namespace hfe
} // namespace dice
