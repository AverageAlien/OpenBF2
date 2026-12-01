#!/usr/bin/env python3
"""Lists how the OpenBF2 active protection would classify every projectile template of a mod.

Mirrors aps::projectileActivated (Game/Objects/ActiveProtectionCompTemplate.cpp) offline:
apsThreat 0 never, 1 always; -1 (default): explosive (detonation.explosionMaterial and a radius),
not artillery (PreDestinedFollowComp), then either guided/propelled (seek or follow component,
acceleration > 0) or unguided with physicsType Point, damage >= 200 and fired at >= 100 m/s (the
launcher weapon's velocity).

Usage: list_threats.py [mod folder]   (default: the openbf2 mod)
"""
import os
import re
import sys
import zipfile

MOD = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ.get("BF2_GAME_DIR", "."), "mods", "openbf2")
UNGUIDED_MIN_SPEED = 100.0
UNGUIDED_MIN_DAMAGE = 200.0


def archives(mod):
    order = []
    for script in ("ServerArchives.con", "ClientArchives.con"):
        path = os.path.join(mod, script)
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="latin-1"):
            parts = line.split()
            if len(parts) >= 3 and parts[0].lower() == "filemanager.mountarchive" and parts[2].lower() == "objects":
                if parts[1] not in order:
                    order.append(parts[1])
    return order


def files(mod):
    seen = {}
    for name in archives(mod):
        path = os.path.join(mod, name)
        if not os.path.exists(path):
            continue
        with zipfile.ZipFile(path) as z:
            for entry in z.namelist():
                low = entry.lower()
                if (low.endswith(".tweak") or low.endswith(".con")) and low not in seen:
                    seen[low] = z.read(entry).decode("latin-1")
    return seen


def main():
    projectiles = {}
    velocity = {}
    current = None
    weapon = None
    for text in files(MOD).values():
        for raw in text.splitlines():
            line = raw.strip()
            m = re.match(r"(?i)ObjectTemplate\.(create|activeSafe)\s+(\S+)\s+(\S+)", line)
            if m:
                kind, name = m.group(2).lower(), m.group(3).lower()
                current = projectiles.setdefault(name, {"comps": set()}) if kind == "genericprojectile" else None
                weapon = name if kind == "genericfirearm" else None
                if weapon:
                    velocity.setdefault(weapon, {})
                continue
            m = re.match(r"(?i)ObjectTemplate\.(\S+)\s*(.*)", line)
            if not m:
                continue
            prop, value = m.group(1).lower(), m.group(2).strip()
            if weapon and prop == "projectiletemplate":
                velocity[weapon]["projectile"] = value.lower()
            elif weapon and prop == "velocity":
                velocity[weapon]["velocity"] = value
            if current is None:
                continue
            if prop == "physicstype":
                current["physics"] = value
            elif prop == "detonation.explosionmaterial":
                current["material"] = value
            elif prop == "createcomponent":
                current["comps"].add(value.lower())
            elif prop == "acceleration":
                current["acceleration"] = value
            elif prop == "apsthreat":
                current["aps"] = value
            elif prop == "damage":
                current["damage"] = value
            elif prop == "detonation.explosionradius":
                current["radius"] = value

    speeds = {}
    for w in velocity.values():
        if "projectile" in w and "velocity" in w:
            try:
                speeds.setdefault(w["projectile"], []).append(float(w["velocity"]))
            except ValueError:
                pass

    rows = []
    for name, p in sorted(projectiles.items()):
        physics = p.get("physics", "none")
        def num(key, default):
            try:
                return float(p.get(key, default))
            except ValueError:
                return default
        explosive = "material" in p and p["material"].strip() not in ("-1", "") and num("radius", 0.0) > 0
        artillery = "predestinedfollowcomp" in p["comps"]
        guided = bool(p["comps"] & {"seekclosesttargetcomp", "fixedtargetcomp", "defaultfollowcomp", "predestinedfollowcomp"})
        try:
            propelled = float(p.get("acceleration", "0")) > 0
        except ValueError:
            propelled = False
        launch = speeds.get(name, [])
        aps = p.get("aps", "-1")
        if aps == "0":
            verdict, why = "no", "apsThreat 0"
        elif aps == "1":
            verdict, why = "THREAT", "apsThreat 1"
        elif not explosive:
            verdict, why = "no", "no explosion"
        elif artillery:
            verdict, why = "no", "artillery"
        elif guided or propelled:
            verdict, why = "THREAT", "guided" if guided else "propelled"
        elif physics.lower() not in ("point", "1"):
            verdict, why = "no", "unguided, physics " + physics
        elif num("damage", 10.0) < UNGUIDED_MIN_DAMAGE:
            verdict, why = "no", "unguided, damage %g" % num("damage", 10.0)
        elif launch and max(launch) >= UNGUIDED_MIN_SPEED:
            verdict, why = "THREAT", "fast, launched at %g m/s" % max(launch)
        elif launch:
            verdict, why = "no", "slow, launched at %g m/s" % max(launch)
        else:
            verdict, why = "THREAT if >= 100 m/s", "unguided, launcher speed unknown"
        rows.append((verdict, name, why))
    for verdict in ("THREAT", "THREAT if >= 100 m/s", "no"):
        group = [r for r in rows if r[0] == verdict]
        print("== %s (%d)" % (verdict, len(group)))
        for _, name, why in group:
            print("  %-45s %s" % (name, why))


main()
