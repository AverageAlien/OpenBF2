"""Rebuilds the Iron Fist model's other geoms and its texture from a hand-edited G0L0 in ironfist.blend.

Run with Blender 5.2 and the bf2-blender add-on (io_scene_bf2) installed, with ironfist.blend closed:
    blender -b ironfist.blend --python regen_from_g0l0.py -- [--keep-texture] [--previews <dir>]

G0L0__aps_ironfist is the master: everything else is made from it.
  - G0L0: every vertex in vertex group mesh1, only the UV0 map, unwrapped again.
  - Colours come from G0L0's own materials: each face takes its material's Principled Base Color (else
    its viewport colour), and its gloss from the Roughness (0.5 = 0.18, the old tan; 0.2 = 0.46; 0.8 = 0.03).
    The texture is baked on the new unwrap: colour x AO x grime, gloss in alpha. The materials stay on
    G0L0 in the .blend for the next edit; the exported model uses only the BF2 material aps_ironfist.
  - G1L0 = G0L0, G1L1 and G1L2 = decimated copies, each face on a flat patch of its material's colour in
    the right-hand strip; G2L0 (wreck) = G1L1 on the burnt patch.
With --keep-texture the UVs and the colours are kept as they are (a texture painted by hand); only the
gloss is baked again from the materials (the image editor's brush always paints alpha).
Then it exports out/aps_ironfist.bundledmesh, out/aps_ironfist_c.dds and .png, saves ironfist.blend
(the first run's file is kept as ironfist.blend.before-regen) and prints the tube mouths as a BF2
fireOffset for build_aps.py. Run build_aps.py afterwards to pack them.
"""
import math
import os
import shutil
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
BLEND = os.path.join(HERE, "ironfist.blend")
NAME = "aps_ironfist"
LOD_TRIS = {1: 0.40, 2: 0.13}          # share of LOD0's triangles
BURNT = (0.0097, 0.0086, 0.0075)
BURNT_GLOSS = 0.02
ATLAS_WIDTH = 0.86                     # the baked islands; the strip to the right holds the flat patches
PATCH_U = 0.93
PATCH_HALF = 0.05
PATCH_STEP = 0.11
TEXTURE_SIZE = 256
ZONE_ATTRIBUTE = "aps_zone"            # the earlier colour zones, replaced by G0L0's materials


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    previews = argv[argv.index("--previews") + 1] if "--previews" in argv else None
    return previews, "--keep-texture" in argv


def objects():
    return {g: bpy.data.objects[f"{g}__{NAME}"] for g in ("G0L0", "G1L0", "G1L1", "G1L2", "G2L0")}


def select_only(obj):
    bpy.context.view_layer.objects.active = obj
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)


# ---------------------------------------------------------------------------------------------
# Master clean-up

def clean_master(obj):
    mesh = obj.data
    for layer in [u for u in mesh.uv_layers if u.name != "UV0"]:
        mesh.uv_layers.remove(layer)
    mesh.uv_layers.active = mesh.uv_layers["UV0"]
    for i in reversed(range(len(mesh.materials))):
        if mesh.materials[i] is None or not any(p.material_index == i for p in mesh.polygons):
            mesh.materials.pop(index=i)
    if ZONE_ATTRIBUTE in mesh.attributes:
        mesh.attributes.remove(mesh.attributes[ZONE_ATTRIBUTE])
    group = obj.vertex_groups.get("mesh1") or obj.vertex_groups.new(name="mesh1")
    for other in [g for g in obj.vertex_groups if g != group]:
        obj.vertex_groups.remove(other)
    group.add([v.index for v in mesh.vertices], 1.0, 'REPLACE')


def paint_colour(material):
    """Linear colour and gloss of one of G0L0's materials."""
    colour, roughness = tuple(material.diffuse_color[:3]), material.roughness
    bsdf = material.node_tree and next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf:
        if not bsdf.inputs["Base Color"].is_linked:
            colour = tuple(bsdf.inputs["Base Color"].default_value[:3])
        if not bsdf.inputs["Roughness"].is_linked:
            roughness = bsdf.inputs["Roughness"].default_value
    gloss = 0.72 * (1.0 - roughness) ** 2
    return colour, gloss


def paint_slots(master):
    """(colour, gloss) per material slot of G0L0, and the patch v of each slot and of the burnt patch."""
    slots = [paint_colour(m) for m in master.data.materials]
    if len(slots) + 1 > int(1.0 / PATCH_STEP):
        raise SystemExit(f"[regen] G0L0 has {len(slots)} materials; the patch strip holds {int(1.0 / PATCH_STEP) - 1}")
    patch_v = [0.94 - i * PATCH_STEP for i in range(len(slots) + 1)]
    for i, (colour, gloss) in enumerate(slots):
        used = sum(1 for p in master.data.polygons if p.material_index == i)
        print(f"[regen] material {i} {master.data.materials[i].name}: linear colour "
              f"{colour[0]:.3f}/{colour[1]:.3f}/{colour[2]:.3f}, gloss {gloss:.2f}, {used} faces")
    return slots, patch_v


# ---------------------------------------------------------------------------------------------
# Unwrap and bake

def unwrap(obj):
    """Unwraps each material's faces on their own, so no island holds two colours (the texture filter and
    DXT blocks would blend them along the border), then packs all islands at one texel density."""
    select_only(obj)
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_mode(type='FACE')
    for index in range(len(obj.data.materials)):
        bpy.ops.mesh.select_all(action='DESELECT')
        obj.active_material_index = index
        bpy.ops.object.material_slot_select()
        bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.02, area_weight=0.0)
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(rotate=True, margin=0.02)
    bpy.ops.object.mode_set(mode='OBJECT')
    for loop in obj.data.uv_layers["UV0"].data:
        loop.uv = (loop.uv.x * ATLAS_WIDTH, loop.uv.y)


def bake_material(name, image, colour=None, gloss=None):
    """Emission material for one bake pass: colour x AO x grime, or the flat gloss value."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    links.new(emission.outputs[0], out.inputs["Surface"])
    if gloss is not None:
        emission.inputs["Color"].default_value = (gloss, gloss, gloss, 1.0)
    else:
        ao = nodes.new("ShaderNodeAmbientOcclusion")
        ao.inputs["Distance"].default_value = 0.08
        ao.samples = 32
        lift = nodes.new("ShaderNodeMapRange")       # AO 0..1 -> 0.45..1: shadows in creases, not black
        lift.inputs["To Min"].default_value = 0.45
        noise = nodes.new("ShaderNodeTexNoise")       # grime: slow, faint variation
        noise.inputs["Scale"].default_value = 18.0
        noise.inputs["Detail"].default_value = 6.0
        grime = nodes.new("ShaderNodeMapRange")
        grime.inputs["To Min"].default_value = 0.85
        grime.inputs["To Max"].default_value = 1.05
        rgb = nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*colour, 1.0)
        mul1 = nodes.new("ShaderNodeMix")
        mul1.data_type = 'RGBA'
        mul1.blend_type = 'MULTIPLY'
        mul1.inputs["Factor"].default_value = 1.0
        mul2 = nodes.new("ShaderNodeMix")
        mul2.data_type = 'RGBA'
        mul2.blend_type = 'MULTIPLY'
        mul2.inputs["Factor"].default_value = 1.0
        links.new(ao.outputs["AO"], lift.inputs["Value"])
        links.new(noise.outputs["Fac"], grime.inputs["Value"])
        links.new(rgb.outputs[0], mul1.inputs[6])
        links.new(lift.outputs["Result"], mul1.inputs[7])
        links.new(mul1.outputs[2], mul2.inputs[6])
        links.new(grime.outputs["Result"], mul2.inputs[7])
        links.new(mul2.outputs[2], emission.inputs["Color"])
    target = nodes.new("ShaderNodeTexImage")
    target.image = image
    nodes.active = target
    return mat


def fresh_image(old, keep_pixels=False):
    """A new image in place of the packed one: a packed image saves into its packed copy, not to a file."""
    image = bpy.data.images.new(f"{NAME}_c_new", TEXTURE_SIZE, TEXTURE_SIZE, alpha=True)
    image.colorspace_settings.name = 'sRGB'
    image.alpha_mode = 'CHANNEL_PACKED'            # alpha is the gloss map, not transparency
    image.use_fake_user = True                     # no material node uses it; kept in the .blend for hand edits
    if old and keep_pixels:
        image.pixels = old.pixels[:]
    if old:
        old.user_remap(image)
        bpy.data.images.remove(old)
    image.name = f"{NAME}_c"
    return image


def to_srgb(c):
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def bake_pass(master, image, slots, gloss_pass):
    """Bakes G0L0's faces into `image`, each with its material slot's bake material."""
    bake_obj = bpy.data.objects.new("regen_bake", master.data.copy())
    bpy.context.scene.collection.objects.link(bake_obj)
    mesh = bake_obj.data
    materials = [bake_material(f"regen_bake_{i}", image, colour=None if gloss_pass else colour,
                               gloss=gloss if gloss_pass else None)
                 for i, (colour, gloss) in enumerate(slots)]
    for i, mat in enumerate(materials):
        mesh.materials[i] = mat                    # same slots, so each face keeps its material index
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 4 if gloss_pass else 64
    scene.render.bake.margin = 4
    hidden = [o for o in scene.objects if o != bake_obj and not o.hide_render]
    for o in hidden:
        o.hide_render = True                       # the AO must not see the other LODs at the same spot
    select_only(bake_obj)
    bpy.ops.object.bake(type='EMIT')
    for o in hidden:
        o.hide_render = False
    bpy.data.objects.remove(bake_obj)
    bpy.data.meshes.remove(mesh)
    for mat in materials:
        bpy.data.materials.remove(mat)


def bake(master, image, slots, patch_v, colours=True):
    """Colour pass (unless `colours` is off), gloss pass into alpha, then the flat patches."""
    size = image.size[0]
    if colours:
        image.pixels = [0.0] * (size * size * 4)
        bake_pass(master, image, slots, gloss_pass=False)
    gloss_image = bpy.data.images.new("regen_gloss", size, size, alpha=False, float_buffer=True)
    gloss_image.colorspace_settings.name = 'Non-Color'
    gloss_image.pixels = [BURNT_GLOSS] * (size * size * 4)
    bake_pass(master, gloss_image, slots, gloss_pass=True)

    pixels = list(image.pixels)
    gloss = gloss_image.pixels[:]
    for i in range(3, size * size * 4, 4):
        pixels[i] = gloss[i - 3]
    bpy.data.images.remove(gloss_image)
    patches = list(slots) + [(BURNT, BURNT_GLOSS)]
    for (colour, patch_gloss), v in zip(patches, patch_v):
        rgb = tuple(to_srgb(c * 0.8) for c in colour)   # about the baked average (AO and grime darken it)
        for y in range(int((v - PATCH_HALF) * size), int((v + PATCH_HALF) * size)):
            for x in range(int((PATCH_U - PATCH_HALF) * size), int((PATCH_U + PATCH_HALF) * size)):
                i = (y * size + x) * 4
                if colours:
                    pixels[i:i + 3] = rgb
                pixels[i + 3] = patch_gloss
    image.pixels = pixels
    image.update()


# ---------------------------------------------------------------------------------------------
# LODs

def tri_count(mesh):
    return sum(len(p.vertices) - 2 for p in mesh.polygons)


def decimated(master, share):
    """A copy of the master reduced to about `share` of its triangles (planar dissolve, then collapse)."""
    target = tri_count(master.data) * share
    temp = bpy.data.objects.new("regen_decimate", master.data.copy())
    bpy.context.scene.collection.objects.link(temp)
    planar = temp.modifiers.new("planar", 'DECIMATE')
    planar.decimate_type = 'DISSOLVE'
    planar.angle_limit = math.radians(2.0)
    planar.delimit = {'NORMAL'}
    triangulate = temp.modifiers.new("triangulate", 'TRIANGULATE')
    collapse = temp.modifiers.new("collapse", 'DECIMATE')
    collapse.decimate_type = 'COLLAPSE'
    ratio = 1.0
    result = None
    for _ in range(6):
        collapse.ratio = ratio
        depsgraph = bpy.context.evaluated_depsgraph_get()
        if result:
            bpy.data.meshes.remove(result)
        result = bpy.data.meshes.new_from_object(temp.evaluated_get(depsgraph), preserve_all_data_layers=True,
                                                 depsgraph=depsgraph)
        tris = tri_count(result)
        if tris <= target * 1.1:
            break
        ratio *= target / tris
    old = temp.data
    bpy.data.objects.remove(temp)
    bpy.data.meshes.remove(old)
    return result


def patch_uvs(mesh, patch_v, burnt=False):
    """Each face samples the middle of its material's flat patch (or the burnt one)."""
    uv = mesh.uv_layers["UV0"]
    for poly in mesh.polygons:
        v = patch_v[-1] if burnt else patch_v[poly.material_index]
        for li in poly.loop_indices:
            uv.data[li].uv = (PATCH_U, v)


def put_mesh(obj, mesh, material, sharp_from_angle):
    old = obj.data
    mesh.name = obj.name.replace("__", "_")
    obj.data = mesh
    if old.users == 0:
        bpy.data.meshes.remove(old)
    mesh.materials.clear()
    mesh.materials.append(material)
    for poly in mesh.polygons:
        poly.material_index = 0
    for group in list(obj.vertex_groups):
        obj.vertex_groups.remove(group)
    obj.vertex_groups.new(name="mesh1").add([v.index for v in mesh.vertices], 1.0, 'REPLACE')
    if sharp_from_angle:
        for poly in mesh.polygons:
            poly.use_smooth = True
        mesh.set_sharp_from_angle(angle=math.radians(35.0))


# ---------------------------------------------------------------------------------------------
# Reports, previews, export

def tube_mouths(mesh):
    """Centre of the faces that face most along +Y at the front of the mesh: the launcher mouths."""
    front = max(v.co.y for v in mesh.vertices)
    faces = [p for p in mesh.polygons if p.normal.y > 0.7 and p.center.y > front - 0.05]
    if not faces:
        return None
    area = sum(p.area for p in faces)
    return [sum(p.center[k] * p.area for p in faces) / area for k in range(3)]


def report(objs):
    for name, obj in objs.items():
        dims = obj.dimensions
        print(f"[regen] {obj.name}: {tri_count(obj.data)} tris, {dims.x:.2f} x {dims.y:.2f} x {dims.z:.2f} m")
    mouth = tube_mouths(objs["G0L0"].data)
    if mouth:
        print(f"[regen] tube mouths at Blender {mouth[0]:.3f}/{mouth[1]:.3f}/{mouth[2]:.3f}"
              f" = BF2 fireOffset {mouth[0]:.2f}/{mouth[2]:.2f}/{mouth[1]:.2f}")


def render_previews(folder, shown, image):
    from mathutils import Vector
    os.makedirs(folder, exist_ok=True)
    mat = bpy.data.materials.new("regen_preview")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.7
    scene = bpy.context.scene
    hidden = [o for o in scene.objects if o.type == 'MESH' and o not in shown]
    for o in hidden:
        o.hide_render = True
    originals = []
    for o in shown:
        originals.append(o.data.materials[0])
        o.data.materials[0] = mat
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 32
    scene.render.resolution_x = 480
    scene.render.resolution_y = 480
    world = bpy.data.worlds.new("regen_preview")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.35, 0.4, 0.45, 1.0)
    scene.world = world
    sun = bpy.data.objects.new("regen_sun", bpy.data.lights.new("regen_sun", 'SUN'))
    scene.collection.objects.link(sun)
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    camera = bpy.data.objects.new("regen_camera", bpy.data.cameras.new("regen_camera"))
    scene.collection.objects.link(camera)
    camera.data.type = 'ORTHO'
    scene.camera = camera
    lo = min(v.co.z for o in shown for v in o.data.vertices)
    hi = max(v.co.z for o in shown for v in o.data.vertices)
    target = Vector((0, 0, (lo + hi) / 2))
    camera.data.ortho_scale = (hi - lo) * 1.3
    for obj in shown:
        others = [o for o in shown if o is not obj]
        for o in others:
            o.hide_render = True
        obj.hide_render = False
        for view, position in {"front_left": (-1.6, 2.0, 1.2), "rear_right": (1.7, -1.8, 1.0)}.items():
            camera.location = target + Vector(position)
            camera.rotation_euler = (target - camera.location).to_track_quat('-Z', 'Y').to_euler()
            scene.render.filepath = os.path.join(folder, f"{obj.name.split('__')[0]}_{view}.png")
            bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(camera)
    bpy.data.objects.remove(sun)
    bpy.data.worlds.remove(world)
    for o, m in zip(shown, originals):
        o.data.materials[0] = m
    bpy.data.materials.remove(mat)
    for o in list(hidden) + list(shown):
        o.hide_render = False


def export(root, image, master, material):
    """Exports with G0L0 on the BF2 material alone; its own materials are put back afterwards."""
    slots = list(master.data.materials)
    indices = [p.material_index for p in master.data.polygons]
    master.data.materials.clear()
    master.data.materials.append(material)
    for poly in master.data.polygons:
        poly.material_index = 0
    try:
        write_files(root, image)
    finally:
        master.data.materials.clear()
        for mat in slots:
            master.data.materials.append(mat)
        for poly, index in zip(master.data.polygons, indices):
            poly.material_index = index


def write_files(root, image):
    from bl_ext.user_default.io_scene_bf2.core.mesh import export_mesh
    from bl_ext.user_default.io_scene_bf2.core.utils import save_img_as_dds
    os.makedirs(OUT, exist_ok=True)
    for name in (f"{NAME}.bundledmesh", f"{NAME}_c.dds", f"{NAME}_c.png"):
        path = os.path.join(OUT, name)
        if os.path.exists(path) and not os.path.exists(path + ".before-regen"):
            shutil.copy2(path, path + ".before-regen")
    export_mesh(root, os.path.join(OUT, f"{NAME}.bundledmesh"), mesh_type='BundledMesh',
                texture_paths=[], save_backfaces=True, apply_modifiers=True, triangulate=True)
    save_img_as_dds(image, os.path.join(OUT, f"{NAME}_c.dds"), compression='DXT5')
    image.filepath_raw = os.path.join(OUT, f"{NAME}_c.png")
    image.file_format = 'PNG'
    image.save()
    image.pack()
    image.alpha_mode = 'CHANNEL_PACKED'            # save_img_as_dds sets STRAIGHT
    print(f"[regen] wrote {OUT}")


def main():
    previews, keep_texture = args()
    if os.path.normcase(bpy.data.filepath or "") != os.path.normcase(BLEND):
        bpy.ops.wm.open_mainfile(filepath=BLEND)
    if not os.path.exists(BLEND + ".before-regen"):
        shutil.copy2(BLEND, BLEND + ".before-regen")
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')     # the file may have been saved in Edit mode
    objs = objects()
    master = objs["G0L0"]
    image = bpy.data.images.get(f"{NAME}_c")
    material = bpy.data.materials[NAME]

    if not bpy.data.materials[NAME].texture_slot_0:
        raise SystemExit(f"[regen] the BF2 material {NAME} has no texture path")

    clean_master(master)
    slots, patch_v = paint_slots(master)
    image = fresh_image(image, keep_pixels=keep_texture)
    if not keep_texture:
        unwrap(master)
    bake(master, image, slots, patch_v, colours=not keep_texture)

    put_mesh(objs["G1L0"], master.data.copy(), material, sharp_from_angle=False)
    lod1 = decimated(master, LOD_TRIS[1])
    lod2 = decimated(master, LOD_TRIS[2])
    wreck = lod1.copy()
    patch_uvs(lod1, patch_v)
    patch_uvs(lod2, patch_v)
    patch_uvs(wreck, patch_v, burnt=True)
    put_mesh(objs["G1L1"], lod1, material, sharp_from_angle=True)
    put_mesh(objs["G1L2"], lod2, material, sharp_from_angle=True)
    put_mesh(objs["G2L0"], wreck, material, sharp_from_angle=True)
    for obj in objs.values():
        if ZONE_ATTRIBUTE in obj.data.attributes:
            obj.data.attributes.remove(obj.data.attributes[ZONE_ATTRIBUTE])

    report(objs)
    if previews:
        render_previews(previews, [objs["G1L0"], objs["G1L1"], objs["G1L2"]], image)
    export(bpy.data.objects[f"BundledMesh_{NAME}"], image, master, material)
    bpy.ops.wm.save_as_mainfile(filepath=BLEND)


main()
