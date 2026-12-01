#!/usr/bin/env python3
"""Builds the OpenBF2 active protection (Iron Fist) tank clones into mods/openbf2/aps_objects.zip.

Each clone is a copy of a tank as the game loads it (the first archive at Objects that holds the
file wins, as in the game: armorbuff_objects.zip before Objects_server.zip). Every template the
tank's .con/.tweak create or activate gets the clone suffix; meshes, collision meshes, AI templates
and sound files are shared with the original. Iron Fist modules (a SimpleObject with the engine's
ActiveProtection component, see OpenBF2 Game/Objects/ActiveProtectionCompTemplate.h) are added to
the turret.

The module model and its texture come from model/out/, written by Blender from model/ironfist.blend:
model/regen_from_g0l0.py after a hand edit of its G0L0 mesh (model/build_ironfist_model.py made the
first version from scratch). When a module fires, the engine starts
e_aps_ironfist_fire at it: the rocket pod's launch flash and smoke, and the crew's fire sound as a 3D sound.

The HUD part goes into aps_menu.zip: HudElementsVehicleBasic.con (the game's own, with the arc and
charge nodes added to the turret-direction panel; the engine fills their variables, OpenBF2
Menu/HudAps.cpp) and the arc textures apsArc_10..360 (a 56x56 ring, radius 25, 2.25 px wide, arc
centred on the top; .tga and the .dds the rebuilt texture manager loads). The panel itself is enlarged
and its stock icons centred (PANEL_LAYOUT); that applies to every vehicle with the turret icon.

The crew's sounds go into aps_common.zip: Sound/ModGameSounds.con (the engine runs it after
GameSounds.con) defines HUD_APS_Track (the jets' looping missile-lock tone), HUD_APS_Fire (the first
of the smoke launcher's three pops, cut from smoke_fire.wav: Sound/Hud/aps_fire.wav) and HUD_APS_Ready
(the smoke launcher's reload sound). OpenBF2 Menu/HudAps.cpp plays them.

aps_objects.zip is mounted first at Objects, aps_menu.zip first at Menu and aps_common.zip first at
Common in ServerArchives.con and ClientArchives.con (copies of the old files: *.con.before-aps). Rerun after changing
build_armorbuff.py's output.

Usage: build_aps.py [--mod <mod folder>]
"""
import argparse
import io
import math
import os
import re
import shutil
import sys
import zipfile

# Battlefield 2 folder (holds BF2.exe and mods/); the current folder when BF2_GAME_DIR is unset
GAME = os.environ.get("BF2_GAME_DIR", ".")
ARCHIVE = "aps_objects.zip"
MENU_ARCHIVE = "aps_menu.zip"
COMMON_ARCHIVE = "aps_common.zip"
SMOKE_FIRE = "Weapons/Armament/missiles/smokeflare/Sounds/smoke_fire.wav"
FIRE_CUT_END = 0.46        # seconds: the first pop and its decay, before the second pop at 0.48 s
FIRE_FADE_FROM = 0.30
HUD_SCRIPT = "HUD/HudSetup/Vehicles/HudElementsVehicleBasic.con"
ARC_DIR = "HUD/Texture/Ingame/Vehicles/Icons/Hud/Navigation"
ARC_SIZE = 56          # the picture node is 56x56, centred on the hull icon's centre
ARC_RADIUS = 25.0
ARC_WIDTH = 2.25
# The turret-direction panel, enlarged so the arcs fit inside its bevelled frame, with the stock hull
# and barrel icons moved to its centre (stock: frame 375 550 69 52, icon centre 407/577, 2.5 px left of
# and 1 px below the frame's centre). HudAps.cpp's kIconCenterX/Y must match ICON_CENTRE.
ICON_CENTRE = (410, 576)
PANEL_LAYOUT = [
    ("VehicleTurretBackground", "375 550 69 52", "371 547 78 58"),
    ("VehicleTurretBase", "397 563 20 28", "400 562 20 28"),
    ("VehicleTurretBarrel", "401 559 12 25", "404 558 12 25"),
]
HUD_SLOTS = 4          # HudAps::kSlots

MODULE_GEOMETRY = "aps_ironfist"
MODULE_DIR = "Vehicles/Common/APS/IronFist"
MODEL_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model", "out")
MODEL_FILES = [
    # (file written by model/regen_from_g0l0.py, path in aps_objects.zip)
    (MODULE_GEOMETRY + ".bundledmesh", MODULE_DIR + "/Meshes/" + MODULE_GEOMETRY + ".bundledmesh"),
    (MODULE_GEOMETRY + "_c.dds", MODULE_DIR + "/Textures/" + MODULE_GEOMETRY + "_c.dds"),
]

# The effect a module plays when it fires (ObjectTemplate.activeProtection.fireEffect): the rocket pod's
# launch flash, smoke and light, plus the crew's fire sound as a 3D sound everyone near hears.
FIRE_EFFECT = "e_aps_ironfist_fire"
FIRE_EFFECT_PARTS = [
    # (stock emitter of e_muzz_rocketpod, its position in that bundle turned round: the pod's effect
    # blows backwards out of the pod, so each emitter is mirrored to the front and turned 180 degrees)
    ("em_muzz_rocketpod_smokepuff", "0/0/0.522287"),
    ("em_muzz_rocketpod_bigGlow", "0/0/0"),
    ("em_muzz_rocketpod_hotspot", "0/0/0.06104"),
    ("em_muzz_rocketpod_lightsource", "0/0/0.42"),
    ("em_muzz_rocketPod_glow", "0/0/0.125"),
    ("em_muzz_rocketpod_flames", "0/0/0.13148"),
]
FIRE_EFFECT_ROTATION = "180/0/0"
FIRE_SOUND = "common/sound/hud/aps_fire.wav"

# The interceptor's path (ObjectTemplate.activeProtection.interceptorEffect): the engine places this effect
# every INTERCEPTOR_SPACING metres from the barrels to the blast. Copies of two stock emitters, cut short:
# the unguided rocket trail's hot spark (a quick flash along the line) and the rifle grenade's thin smoke.
INTERCEPTOR_EFFECT = "e_aps_ironfist_trail"
INTERCEPTOR_SPACING = "0.4"
INTERCEPTOR_PARTS = [
    # (stock .tweak in Objects_server.zip, stock emitter, our copy, property overrides)
    ("Effects/weapons/trails/e_dumbrocket_trail/e_dumbrocket_trail.tweak", "em_dumbrocket_trail_hotspot",
     "em_aps_ironfist_trail_flash",
     {"emitTime": "0.04", "emitFrequency": "50", "preWarmTime": "0", "emitSpeed": "0", "timeToLive": "0.12",
      "emitDirection": "0/0/1"}),
    ("Effects/weapons/trails/e_rifgrenade_trail/e_rifgrenade_trail.tweak", "em_rifgrenade_trail_smoke",
     "em_aps_ironfist_trail_smoke",
     {"emitTime": "0.08"}),
]

# The module settings (ObjectTemplate.activeProtection.*), the same for every clone for now.
MODULE_SETTINGS = [
    ("horizontalArc", "120"),
    ("verticalMin", "-20"),
    ("verticalMax", "20"),
    ("reactionTime", "0.3"),
    ("minThreatSpeed", "20"),
    ("maxThreatSpeed", "200"),
    ("reloadTime", "5"),
    ("charges", "4"),
    ("interceptDistance", "3"),
    ("hitMargin", "1"),
    ("fireEffect", FIRE_EFFECT),
    ("fireOffset", "0/0.49/0.29"),     # the tube mouths of model/ironfist.blend (regen_from_g0l0.py prints them)
    ("interceptorEffect", INTERCEPTOR_EFFECT),
    ("interceptorSpacing", INTERCEPTOR_SPACING),
]

# source tank folder, its .con/.tweak stem, the old name part, the new one, the turret template,
# extra renames for templates that do not carry the old name (old part, new part), and the modules:
# (position on the turret, yaw/pitch/roll). Positive yaw turns a module to the right (+x), as the
# stock smoke launcher barrels show. Positions sit on the turret roof beside the hatches: y is the roof
# height under the module's base (ray casts down onto each turret mesh, geometry part 1, Geom 1 LOD 0).
CLONES = [
    {
        "folder": "Vehicles/Land/USTNK_M1A2",
        "stem": "ustnk_m1a2",
        "old": "ustnk_m1a2",
        "new": "ustnk_m1a2_aps",
        "turret": "USTNK_M1A2_Turret",
        "modules": [("1.2962/0.93/0.1985", "55/0/0"), ("-1.3137/0.93/0.2255", "-55/0/0")],
    },
    {
        "folder": "Vehicles/Land/RUTNK_T90",
        "stem": "RUTNK_T90",
        "old": "rutnk_t90",
        "new": "rutnk_t90_aps",
        "turret": "RUTNK_T90_Turret",
        "extra": [("T90GunProjectile", "T90GunProjectile_APS")],
        "modules": [("1.2328/0.9991/-0.2382", "55/0/0"), ("-1.2164/1.0225/-0.2342", "-55/0/0")],
    },
    {
        "folder": "Vehicles/Land/tnk_type98",
        "stem": "tnk_type98",
        "old": "tnk_type98",
        "new": "tnk_type98_aps",
        "turret": "TNK_Type98_Turret",
        "extra": [("Type98GunProjectile", "Type98GunProjectile_APS")],
        "modules": [("1.05/0.6015/-0.3187", "55/0/0"), ("-1.0669/0.5986/-0.3177", "-55/0/0")],
    },
]

# Lines whose argument names a mesh, collision mesh or AI template: never renamed.
KEEP_ARGUMENT = {"objecttemplate.geometry", "objecttemplate.collisionmesh", "objecttemplate.setcollisionmesh",
                 "objecttemplate.aitemplate"}


def object_archives(mod):
    order = []
    for script in ("ServerArchives.con", "ClientArchives.con"):
        with open(os.path.join(mod, script), encoding="latin-1") as f:
            for line in f:
                parts = line.split()
                if (len(parts) >= 3 and parts[0].lower() == "filemanager.mountarchive"
                        and parts[2].lower() == "objects" and parts[1] != ARCHIVE and parts[1] not in order):
                    order.append(parts[1])
    return order


def read_game_file(mod, path):
    for name in object_archives(mod):
        with zipfile.ZipFile(os.path.join(mod, name)) as z:
            for entry in z.namelist():
                if entry.lower() == path.lower():
                    return z.read(entry).decode("latin-1"), name
    raise SystemExit("not in the mod's object archives: " + path)


def rename_case(name, old, new):
    """old -> new inside name, keeping the case the name spells old in (USTNK_M1A2 -> USTNK_M1A2_APS)."""
    suffix = new[len(old):]

    def repl(m):
        return m.group(0) + (suffix.upper() if m.group(0).isupper() else suffix)

    return re.sub(re.escape(old), repl, name, count=1, flags=re.IGNORECASE)


def clone_text(text, mapping, drop_geometry):
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        low = stripped.lower()
        if drop_geometry and (low.startswith("geometrytemplate.") or low.startswith("collisionmanager.")):
            continue
        tokens = stripped.split()
        if tokens and tokens[0].lower() not in KEEP_ARGUMENT:
            renamed = [mapping.get(t.lower(), t) for t in tokens]
            if renamed != tokens:
                line = " ".join(renamed)
        out.append(line)
    return out


def build_clone(mod, spec):
    con_path = spec["folder"] + "/" + spec["stem"] + ".con"
    tweak_path = spec["folder"] + "/" + spec["stem"] + ".tweak"
    con, con_from = read_game_file(mod, con_path)
    tweak, tweak_from = read_game_file(mod, tweak_path)
    print("%s: %s from %s, %s from %s" % (spec["new"], con_path, con_from, tweak_path, tweak_from))

    names = set()
    for text in (con, tweak):
        for m in re.finditer(r"(?im)^\s*ObjectTemplate\.(?:create|activeSafe|active)\s+(?:\S+\s+)?(\S+)\s*$", text):
            names.add(m.group(1))
    mapping = {}
    for name in names:
        rule = next(((old, new) for old, new in [(spec["old"], spec["new"])] + spec.get("extra", [])
                     if old.lower() in name.lower()), None)
        if rule is None:
            raise SystemExit("%s: template %s does not carry the name %s; rename rule needed" % (spec["new"], name, spec["old"]))
        mapping[name.lower()] = rename_case(name, rule[0], rule[1])

    module = spec["new"].upper() + "_IronFist"
    new_stem = spec["new"]

    con_lines = clone_text(con, mapping, True)
    con_lines = [("include %s.tweak" % new_stem) if l.strip().lower() == ("include %s.tweak" % spec["stem"]).lower() else l
                 for l in con_lines]
    module_block = [
        "rem --- [OpenBF2 APS] Iron Fist module (tools/aps/build_aps.py) ---",
        "ObjectTemplate.create SimpleObject " + module,
        "ObjectTemplate.geometry " + MODULE_GEOMETRY,
        "ObjectTemplate.hasMobilePhysics 1",
        # the renderer fades an object out at a distance proportional to its radius x cullRadiusScale; the
        # module is under 1 m across and vanished at about 30 m. A child is drawn only while its parent is,
        # so a large scale just keeps it as long as the tank, on its far LODs
        "ObjectTemplate.cullRadiusScale 10",
        "ObjectTemplate.createComponent ActiveProtection",
    ] + ["ObjectTemplate.activeProtection.%s %s" % kv for kv in MODULE_SETTINGS] + [""]
    include_at = next(i for i, l in enumerate(con_lines) if l.strip().lower().startswith("include "))
    con_lines[include_at:include_at] = module_block

    tweak_lines = clone_text(tweak, mapping, True)
    turret = mapping[spec["turret"].lower()]
    start = next(i for i, l in enumerate(tweak_lines)
                 if re.match(r"(?i)ObjectTemplate\.activeSafe\s+\S+\s+%s$" % re.escape(turret), l.strip()))
    end = next((i for i in range(start + 1, len(tweak_lines))
                if re.match(r"(?i)ObjectTemplate\.(create|activeSafe|active)\s", tweak_lines[i].strip())), len(tweak_lines))
    last_child = max(i for i in range(start, end) if tweak_lines[i].strip().lower().startswith("objecttemplate.addtemplate"))
    while last_child + 1 < end and tweak_lines[last_child + 1].strip().lower().startswith(("objecttemplate.setposition",
                                                                                            "objecttemplate.setrotation")):
        last_child += 1
    added = []
    for position, rotation in spec["modules"]:
        added += ["ObjectTemplate.addTemplate " + module, "ObjectTemplate.setPosition " + position,
                  "ObjectTemplate.setRotation " + rotation]
    tweak_lines[last_child + 1:last_child + 1] = added

    folder = spec["folder"].rsplit("/", 1)[0] + "/" + spec["new"].upper()
    return {
        folder + "/" + new_stem + ".con": "\r\n".join(con_lines).rstrip("\r\n") + "\r\n",
        folder + "/" + new_stem + ".tweak": "\r\n".join(tweak_lines).rstrip("\r\n") + "\r\n",
    }


def fire_effect_con():
    lines = ["rem [OpenBF2 APS] Iron Fist module fire effect (tools/aps/build_aps.py); the engine starts it at",
             "rem the module, its +Z towards the destroyed round",
             "ObjectTemplate.create EffectBundle " + FIRE_EFFECT,
             "ObjectTemplate.floaterMod 0",
             "ObjectTemplate.hasMobilePhysics 0",
             "ObjectTemplate.addTemplate S_" + FIRE_EFFECT]
    for part, position in FIRE_EFFECT_PARTS:
        lines.append("ObjectTemplate.addTemplate " + part)
        lines.append("ObjectTemplate.setPosition " + position)
        lines.append("ObjectTemplate.setRotation " + FIRE_EFFECT_ROTATION)
    lines += ["ObjectTemplate.setStartOnEffects 0",
              "ObjectTemplate.setStopOnEffects 0",
              "ObjectTemplate.timeToLive CRD_NONE/2/0/0",
              "ObjectTemplate.randomAgeFactor CRD_NONE/1/0/0",
              "ObjectTemplate.startAtCreation 0",
              "ObjectTemplate.speedFromPhysics 0",
              "",
              "ObjectTemplate.create Sound S_" + FIRE_EFFECT,
              'ObjectTemplate.soundFilename "%s"' % FIRE_SOUND,
              "ObjectTemplate.loopCount 1",
              "ObjectTemplate.is3dSound 1",
              "ObjectTemplate.stopType 1",
              "ObjectTemplate.volume 1",
              "ObjectTemplate.pitch 1",
              "ObjectTemplate.reverbLevel 1",
              "ObjectTemplate.minDistance 10",
              "ObjectTemplate.halfVolumeDistance 30"]
    return "\r\n".join(lines) + "\r\n"


def stock_emitter(mod, tweak, name, new_name, overrides):
    """The stock emitter's block from `tweak`, renamed, with `overrides` replacing (or adding) properties."""
    with zipfile.ZipFile(os.path.join(mod, "Objects_server.zip")) as z:
        entry = next(e for e in z.namelist() if e.lower() == tweak.lower())
        lines = z.read(entry).decode("latin-1").replace("\r\n", "\n").split("\n")
    start = next(i for i, l in enumerate(lines)
                 if re.match(r"(?i)ObjectTemplate\.create\s+\S+\s+%s\s*$" % re.escape(name), l.strip()))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"(?i)ObjectTemplate\.(create|activeSafe)\s", lines[i].strip())), len(lines))
    block = [l.rstrip() for l in lines[start:end] if l.strip() and not l.strip().lower().startswith("rem")]
    block[0] = re.sub(re.escape(name), new_name, block[0], flags=re.IGNORECASE)
    done = set()
    for i, l in enumerate(block):
        key = l.split()[0].split(".", 1)[-1] if l.startswith("ObjectTemplate.") else None
        if key in overrides:
            block[i] = "ObjectTemplate.%s %s" % (key, overrides[key])
            done.add(key)
    block += ["ObjectTemplate.%s %s" % (k, v) for k, v in overrides.items() if k not in done]
    return block


def interceptor_effect_con(mod):
    lines = ["rem [OpenBF2 APS] Iron Fist interceptor path (tools/aps/build_aps.py); the engine places one every",
             "rem interceptorSpacing metres from the barrels to the destroyed round, +Z along the path",
             "ObjectTemplate.create EffectBundle " + INTERCEPTOR_EFFECT,
             "ObjectTemplate.floaterMod 0",
             "ObjectTemplate.hasMobilePhysics 0"]
    lines += ["ObjectTemplate.addTemplate " + new_name for _, _, new_name, _ in INTERCEPTOR_PARTS]
    lines += ["ObjectTemplate.setStartOnEffects 0",
              "ObjectTemplate.setStopOnEffects 0",
              "ObjectTemplate.timeToLive CRD_NONE/2/0/0",
              "ObjectTemplate.randomAgeFactor CRD_NONE/1/0/0",
              "ObjectTemplate.startAtCreation 0",
              "ObjectTemplate.speedFromPhysics 0"]
    for tweak, name, new_name, overrides in INTERCEPTOR_PARTS:
        lines += [""] + stock_emitter(mod, tweak, name, new_name, overrides)
    return "\r\n".join(lines) + "\r\n"


def mount(mod, archive, point):
    for script in ("ServerArchives.con", "ClientArchives.con"):
        path = os.path.join(mod, script)
        with open(path, "rb") as f:
            data = f.read()
        if (" %s " % archive).encode() in data.replace(b"\r\n", b" \n"):
            continue
        backup = path + ".before-aps"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        with open(path, "wb") as f:
            f.write(("fileManager.mountArchive %s %s\r\n" % (archive, point)).encode() + data)
        print("mounted %s first in %s" % (archive, script))


def arc_image(degrees):
    """A white ring segment of `degrees`, centred on the top, antialiased by 4x supersampling."""
    from PIL import Image
    scale = 4
    size = ARC_SIZE * scale
    img = Image.new("L", (size, size), 0)
    px = img.load()
    centre = size / 2.0
    inner = (ARC_RADIUS - ARC_WIDTH / 2.0) * scale
    outer = (ARC_RADIUS + ARC_WIDTH / 2.0) * scale
    half = math.radians(degrees) / 2.0
    for y in range(size):
        for x in range(size):
            dx = x + 0.5 - centre
            dy = y + 0.5 - centre
            r = math.hypot(dx, dy)
            if inner <= r <= outer and abs(math.atan2(dx, -dy)) <= half:
                px[x, y] = 255
    alpha = img.resize((ARC_SIZE, ARC_SIZE), Image.LANCZOS)
    out = Image.new("RGBA", (ARC_SIZE, ARC_SIZE), (255, 255, 255, 0))
    out.putalpha(alpha)
    return out


def menu_files(mod):
    files = {}
    for degrees in range(10, 361, 10):
        img = arc_image(degrees)
        for ext, fmt in (("tga", "TGA"), ("dds", "DDS")):
            buf = io.BytesIO()
            img.save(buf, format=fmt)
            files["%s/apsArc_%d.%s" % (ARC_DIR, degrees, ext)] = buf.getvalue()

    with zipfile.ZipFile(os.path.join(mod, "Menu_client.zip")) as z:
        text = z.read(HUD_SCRIPT).decode("latin-1")
    lines = text.replace("\r\n", "\n").split("\n")
    for node, old, new in PANEL_LAYOUT:
        hits = [i for i, l in enumerate(lines) if l.split()[-5:] == [node] + old.split()]
        if len(hits) != 1:
            raise SystemExit("%s: the stock line for %s (%s) was not found once" % (HUD_SCRIPT, node, old))
        lines[hits[0]] = lines[hits[0]][:lines[hits[0]].rindex(node)] + node + " " + new
    anchor = next(i for i, l in enumerate(lines) if "turretRotation_barrel" in l)
    block = ["", "rem ---------------- [OpenBF2 APS] protection arcs and charges (Menu/HudAps.cpp, tools/aps/build_aps.py) ----------------",
             "hudBuilder.createSplitNode\t\tTurretDirectionHud ApsHud",
             "hudBuilder.setNodeShowVariable\tApsShow"]
    x = ICON_CENTRE[0] - ARC_SIZE // 2
    y = ICON_CENTRE[1] - ARC_SIZE // 2
    for n in range(HUD_SLOTS):
        block += [
            "",
            "hudBuilder.createPictureNode\t\tApsHud ApsArc%d %d %d %d %d" % (n, x, y, ARC_SIZE, ARC_SIZE),
            "hudBuilder.setPictureNodeVariableTexture ApsArc%dTexture" % n,
            "hudBuilder.setPictureNodeRotateVariable ApsArc%dAngle" % n,
            "hudBuilder.setNodeRGBVariables\tApsArc%dRed ApsArc%dGreen ApsArc%dBlue" % (n, n, n),
            "hudBuilder.setNodeShowVariable\tApsArc%dShow" % n,
            "",
            "hudBuilder.createTextNode\t\tApsHud ApsCharge%d %d %d 16 10" % (n, ICON_CENTRE[0], ICON_CENTRE[1]),
            "hudBuilder.setTextNodeStyle\t\tFonts/digitalSmallNumbers.dif 0",
            "hudBuilder.setTextNodeStringVariable\tApsCharge%dString" % n,
            "hudBuilder.setNodePosVariable 0 ApsCharge%dPosX" % n,
            "hudBuilder.setNodePosVariable 1 ApsCharge%dPosY" % n,
            "hudBuilder.setNodeOffset -8 -5",
            "hudBuilder.setNodeRGBVariables\tApsCharge%dRed ApsCharge%dGreen ApsCharge%dBlue" % (n, n, n),
            "hudBuilder.setNodeShowVariable\tApsArc%dShow" % n,
        ]
    lines[anchor + 1:anchor + 1] = block
    files[HUD_SCRIPT] = "\r\n".join(lines).encode("latin-1")
    return files


def fire_sound(mod):
    """The first pop of the smoke launcher's fire sound, faded out before the second."""
    import struct
    import wave
    with zipfile.ZipFile(os.path.join(mod, "Objects_client.zip")) as z:
        source = wave.open(io.BytesIO(z.read(SMOKE_FIRE)))
    rate, width, channels = source.getframerate(), source.getsampwidth(), source.getnchannels()
    if width != 2:
        raise SystemExit("smoke_fire.wav: expected 16-bit samples")
    end = int(FIRE_CUT_END * rate)
    fade = int(FIRE_FADE_FROM * rate)
    samples = list(struct.unpack("<%dh" % (end * channels), source.readframes(end)))
    for i in range(fade * channels, end * channels):
        frame = i // channels
        samples[i] = int(samples[i] * (end - frame) / float(end - fade))
    out = io.BytesIO()
    target = wave.open(out, "wb")
    target.setnchannels(channels)
    target.setsampwidth(width)
    target.setframerate(rate)
    target.writeframes(struct.pack("<%dh" % len(samples), *samples))
    target.close()
    return out.getvalue()


def common_files(mod):
    def sound(name, path, loop, volume):
        return ["Sound.addSound " + name,
                "ObjectTemplate.soundFilename " + path,
                "ObjectTemplate.loopCount %d" % loop,
                "ObjectTemplate.is3dSound 0",
                "ObjectTemplate.volume %s" % volume,
                "ObjectTemplate.pan 0.5",
                "ObjectTemplate.reverbLevel 0.1",
                ""]
    lines = ["rem [OpenBF2 APS] the crew's active protection sounds (Menu/HudAps.cpp, tools/aps/build_aps.py)", ""]
    lines += sound("HUD_APS_Track", "Common/Sound/Hud/heatseeker_lock_warning.wav", 0, "0.7")
    lines += sound("HUD_APS_Fire", "Common/Sound/Hud/aps_fire.wav", 1, "1")
    lines += sound("HUD_APS_Ready", "objects/weapons/armament/missiles/smokeflare/sounds/smoke_reload.wav", 1, "1")
    return {
        "Sound/ModGameSounds.con": "\r\n".join(lines).encode("latin-1"),
        "Sound/Hud/aps_fire.wav": fire_sound(mod),
    }


def write_zip(path, files):
    temp = path + ".tmp"
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            z.writestr(name, files[name])
    os.replace(temp, path)
    print("wrote %s (%d files)" % (path, len(files)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mod", default=os.path.join(GAME, "mods/openbf2"))
    args = parser.parse_args()

    files = {}
    for spec in CLONES:
        files.update({k: v.encode("latin-1") for k, v in build_clone(args.mod, spec).items()})
    files[MODULE_DIR + "/" + MODULE_GEOMETRY + ".con"] = (
        "rem [OpenBF2 APS] Iron Fist module mesh (aps tools: model/ironfist.blend, regen_from_g0l0.py)\r\n"
        "GeometryTemplate.create BundledMesh %s\r\n"
        "GeometryTemplate.compressVertexData 1\r\n"
        "GeometryTemplate.maxTextureRepeat 16\r\n" % MODULE_GEOMETRY).encode()
    files[MODULE_DIR + "/" + FIRE_EFFECT + ".con"] = fire_effect_con().encode("latin-1")
    files[MODULE_DIR + "/" + INTERCEPTOR_EFFECT + ".con"] = interceptor_effect_con(args.mod).encode("latin-1")
    for source, target in MODEL_FILES:
        with open(os.path.join(MODEL_OUT, source), "rb") as f:
            files[target] = f.read()

    write_zip(os.path.join(args.mod, ARCHIVE), files)
    write_zip(os.path.join(args.mod, MENU_ARCHIVE), menu_files(args.mod))
    write_zip(os.path.join(args.mod, COMMON_ARCHIVE), common_files(args.mod))
    mount(args.mod, ARCHIVE, "Objects")
    mount(args.mod, MENU_ARCHIVE, "Menu")
    mount(args.mod, COMMON_ARCHIVE, "Common")


main()
