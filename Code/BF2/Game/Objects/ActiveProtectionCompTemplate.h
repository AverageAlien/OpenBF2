// [CHOSEN, not recovered] OpenBF2 hard-kill active protection system (APS). No shipped image has it.
//
// A module is any object whose template has `ObjectTemplate.createComponent ActiveProtection`,
// usually a child of a vehicle's turret or hull. It faces its own +Z axis and turns with its parent;
// its arcs and detection range are measured from the parent's pivot, as the HUD draws them.
// While anyone sits in the vehicle, the server checks the live threat projectiles each tick: inside
// the module's arc and detection range, inside its speed window, not from the vehicle itself or the
// crew's team, and on a path that enters the vehicle's bounding box (plus a margin). The first module
// to take a projectile claims it. The reaction time runs per vehicle: it starts when the first module
// of the vehicle takes the projectile and keeps running when the projectile passes into another
// module's arc. After it, the module fires once the projectile is within the intercept distance: the
// projectile detonates where it is (its normal explosion and splash), one charge is used and the
// module reloads. A fire effect and an interceptor trail, when the template names them, play at the module
// for everyone.
//
// The server decides. ActiveProtectionEvent tells the clients each module's state and charges, and
// where a module fired, so a client also detonates its own copy of a round that is not networked
// (tank shells, rockets). Supply crates, supply depots and support soldiers refill the charges.
//
// Threats are the projectiles registered by GenericProjectile::activate. A template's apsThreat picks
// the rule: 0 never, 1 always, -1 (default) automatic. The automatic rule takes explosive rounds
// (an explosion material and radius) that are not artillery (PreDestinedFollowComp), and of those
// every guided or propelled round (missiles, rockets with an engine), plus unguided Point-physics
// rounds with at least kApsUnguidedMinDamage direct damage flying at kApsUnguidedMinSpeed or more
// (tank shells, unguided rockets). That leaves out bullets and autocannon rounds, bombs, hand
// grenades, grenade-launcher rounds and artillery.

#ifndef GAME_OBJECTS_ACTIVEPROTECTIONCOMPTEMPLATE_H
#define GAME_OBJECTS_ACTIVEPROTECTIONCOMPTEMPLATE_H

#include <string>
#include <vector>

#include "IObjectTemplateComponent.h"
#include "../../Math/Vec3.h"
#include "IObjectComponent.h"
#include "../../IO/Console/IConsoleSaveable.h"

namespace dice {
namespace hfe {
namespace world {

class GenericProjectile;
class ActiveProtectionCompTemplate;

// Also the HUD colour and the state byte the network event will carry.
enum ApsModuleState
{
    ApsReady = 0,       // scanning
    ApsTracking = 1,    // a threat is claimed; waiting for the reaction time and the intercept distance
    ApsReloading = 2,   // fired; ready again after the reload time
    ApsEmpty = 3        // no charges left
};

class IActiveProtectionCompTemplate : public IObjectTemplateComponent {};

class IActiveProtectionComp : public IObjectComponent
{
public:
    virtual ApsModuleState getState() const = 0;
    virtual int getCharges() const = 0;
    virtual ActiveProtectionCompTemplate* getModuleTemplate() const = 0;

protected:
    ~IActiveProtectionComp() {}
};

class ActiveProtectionComp : public IActiveProtectionComp
{
public:
    explicit ActiveProtectionComp(ActiveProtectionCompTemplate* componentTemplate);

    virtual void addRef();
    virtual int getRef();
    virtual int release();
    virtual void* queryInterface(unsigned int id) const;
    virtual unsigned int getInterfaceID() const;
    virtual void init(IObject* object);
    virtual void destroy();
    virtual void setObject(IObject* object);
    virtual IObject* getObject() const;
    virtual bool hasUpdate() const;
    virtual void handleUpdate(float deltaTime);

    virtual ApsModuleState getState() const;
    virtual int getCharges() const;
    virtual ActiveProtectionCompTemplate* getModuleTemplate() const;

    virtual ~ActiveProtectionComp();

    // Client: the state and charges the server reported.
    void applyRemote(ApsModuleState state, int charges);
    // Server: adds `fraction` of the full charge count (progress carries over). True when a charge was added.
    bool refill(float fraction);
    // Starts the template's fire effect at the module's fire offset, facing `at` (where the round was
    // destroyed), and lays its interceptor effect along the line to `at`. Does nothing on a dedicated server.
    void playFireEffect(const Vec3& at);

private:
    void setState(ApsModuleState state, const char* reason, bool send = true);
    void sendEvent(bool fired, const Vec3& at, unsigned int projectileTemplateHash);
    void dropTarget(const char* reason);

    int m_refCount;
    ActiveProtectionCompTemplate* m_template;
    IObject* m_object;
    ApsModuleState m_state;
    int m_charges;
    float m_timer;                  // reload time left while reloading
    float m_refillProgress;         // charges refilled but not yet whole
    GenericProjectile* m_target;    // the claimed threat; only valid while it is in the threat list
};

class ActiveProtectionCompTemplate : public IActiveProtectionCompTemplate, public io::IConsoleSaveable
{
public:
    ActiveProtectionCompTemplate();

    virtual void addRef();
    virtual int getRef();
    virtual int release();
    virtual void* queryInterface(unsigned int id) const;
    virtual unsigned int getClassID() const;
    virtual unsigned int getInterfaceID();
    virtual IObjectComponent* createComponent();
    virtual void objectCreated(IObject* object);
    virtual void objectDestroyed(IObject* object);
    virtual void setTemplate(IObjectTemplate* objectTemplate);
    virtual void* queryImplementation(unsigned int id);
    virtual bool makeScript(io::IStream* stream);
    virtual ~ActiveProtectionCompTemplate();

    // Console properties ObjectTemplate.activeProtection.<name>; angles in degrees.
    void  setHorizontalArc(float v)     { m_horizontalArc = v; }
    float getHorizontalArc() const      { return m_horizontalArc; }
    void  setVerticalMin(float v)       { m_verticalMin = v; }
    float getVerticalMin() const        { return m_verticalMin; }
    void  setVerticalMax(float v)       { m_verticalMax = v; }
    float getVerticalMax() const        { return m_verticalMax; }
    void  setReactionTime(float v)      { m_reactionTime = v; }
    float getReactionTime() const       { return m_reactionTime; }
    void  setMinThreatSpeed(float v)    { m_minThreatSpeed = v; }
    float getMinThreatSpeed() const     { return m_minThreatSpeed; }
    void  setMaxThreatSpeed(float v)    { m_maxThreatSpeed = v; }
    float getMaxThreatSpeed() const     { return m_maxThreatSpeed; }
    void  setReloadTime(float v)        { m_reloadTime = v; }
    float getReloadTime() const         { return m_reloadTime; }
    void  setCharges(int v)             { m_charges = v; }
    int   getCharges() const            { return m_charges; }
    void  setInterceptDistance(float v) { m_interceptDistance = v; }
    float getInterceptDistance() const  { return m_interceptDistance; }
    void  setHitMargin(float v)         { m_hitMargin = v; }
    float getHitMargin() const          { return m_hitMargin; }
    // An effect template (usually an EffectBundle with a 3D sound) started at the module when it fires.
    void  setFireEffect(const std::string& v) { m_fireEffect = v; }
    const std::string& getFireEffect() const  { return m_fireEffect; }
    // Where the fire effect starts, in the module's own frame (its barrels).
    void  setFireOffset(const Vec3& v)  { m_fireOffset = v; }
    const Vec3& getFireOffset() const   { return m_fireOffset; }
    // The interceptor's path: this effect template is placed every interceptorSpacing metres from the
    // barrels to where the round was destroyed, each facing along the path.
    void  setInterceptorEffect(const std::string& v) { m_interceptorEffect = v; }
    const std::string& getInterceptorEffect() const  { return m_interceptorEffect; }
    void  setInterceptorSpacing(float v)    { m_interceptorSpacing = v; }
    float getInterceptorSpacing() const     { return m_interceptorSpacing; }

    // How far from the module a threat is first considered: a round at maxThreatSpeed still has the
    // reaction time and two ticks left before it reaches the intercept distance.
    float getDetectionRange() const;

private:
    friend class ActiveProtectionComp;

    int m_refCount;
    float m_horizontalArc;
    float m_verticalMin;
    float m_verticalMax;
    float m_reactionTime;
    float m_minThreatSpeed;
    float m_maxThreatSpeed;
    float m_reloadTime;
    int m_charges;
    float m_interceptDistance;
    float m_hitMargin;
    std::string m_fireEffect;
    Vec3 m_fireOffset;
    std::string m_interceptorEffect;
    float m_interceptorSpacing;
};

namespace aps {

// The automatic rule's limits for unguided rounds: grenade-launcher grenades are slower, autocannon
// and machine-gun rounds do less direct damage.
const float kApsUnguidedMinSpeed = 100.0f;
const float kApsUnguidedMinDamage = 200.0f;

// Called by GenericProjectile: activate registers a threat round, reset and the destructor remove it.
void projectileActivated(GenericProjectile* projectile);
void projectileReset(GenericProjectile* projectile);

// Server: refills the modules of the vehicle `part` belongs to by `fraction` of their full charge
// count (supply crates, depots and support soldiers). True when a module gained a charge.
bool refillVehicle(IObject* part, float fraction);

// Client: applies ActiveProtectionEvent. A firing also detonates the client's own copy of the round
// when it is not networked: the nearest threat of that template within a few metres of `at`.
void applyEvent(IObject* vehicle, int moduleIndex, int state, int charges, bool fired, const Vec3& at,
                unsigned int projectileTemplateHash);

// The modules of a vehicle in tree order; the index is the event's module index.
void collectModules(IObject* vehicle, std::vector<ActiveProtectionComp*>& out);

// Case-insensitive FNV-1a of a template name, as the event carries it.
unsigned int templateNameHash(const std::string& name);

} // namespace aps

} // namespace world
} // namespace hfe
} // namespace dice

#endif // GAME_OBJECTS_ACTIVEPROTECTIONCOMPTEMPLATE_H
