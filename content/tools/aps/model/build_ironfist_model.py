"""Builds the Iron Fist APS module model for OpenBF2 (tools/aps).

Run with Blender 5.2 and the bf2-blender add-on (io_scene_bf2) installed:
    blender -b --python build_ironfist_model.py -- [--previews <dir>]

Writes next to this script:
    ironfist.blend                    the scene, for refining by hand
    out/aps_ironfist.bundledmesh      the game mesh (geom 0 = 1st person, 1 = 3rd person with 3 LODs, 2 = wreck)
    out/aps_ironfist_c.dds            the 256x256 colour map (alpha = gloss, ColormapGloss technique)
and, with --previews, four rendered views of LOD0 as PNG files.

The module sits on its base (origin at the bottom centre) and points along Blender +Y, which the add-on
exports as BF2 +Z: the centre of the module's protection arc. build_aps.py packs the two out/ files.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
NAME = "aps_ironfist"
TEXTURE_GAME_PATH = "objects/vehicles/common/aps/ironfist/textures/aps_ironfist_c.dds"
TEXTURE_SIZE = 256

# Colour zones (material index while building) and their colours (linear; the texture stores sRGB).
TAN, DARK, LENS, PANEL = range(4)
ZONE_COLOURS = {
    TAN: (0.434, 0.332, 0.175),     # sRGB 176 156 116, desert tan
    DARK: (0.006, 0.006, 0.005),
    LENS: (0.004, 0.010, 0.016),
    PANEL: (0.352, 0.296, 0.162),   # sRGB 160 148 112
}
ZONE_GLOSS = {TAN: 0.18, DARK: 0.05, LENS: 0.9, PANEL: 0.25}
BURNT = (0.0097, 0.0086, 0.0075)
# The far LODs and the wreck use no baked islands: each face samples a flat patch in the right-hand strip.
ATLAS_WIDTH = 0.86
PATCH_U = 0.93
PATCH_V = {TAN: 0.92, DARK: 0.78, LENS: 0.64, PANEL: 0.50, "burnt": 0.36}
PATCH_HALF = 0.05

LAUNCHER_PITCH = math.radians(10.0)
LAUNCHER_PIVOT = Vector((0.0, 0.0, 0.20))


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    previews = None
    if "--previews" in argv:
        previews = argv[argv.index("--previews") + 1]
    return previews


# ---------------------------------------------------------------------------------------------
# Geometry

def add_box(bm, size, centre, zone, bevel=0.0, rotation=Matrix.Identity(4)):
    before = set(bm.faces)
    result = bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=result["verts"])
    faces = [f for f in bm.faces if f not in before]
    if bevel > 0.0:
        edges = list({e for f in faces for e in f.edges})
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=1, affect='EDGES', profile=0.5)
        faces = [f for f in bm.faces if f not in before]
    verts = list({v for f in faces for v in f.verts})
    bmesh.ops.transform(bm, matrix=rotation, verts=verts)
    bmesh.ops.translate(bm, vec=Vector(centre), verts=verts)
    for f in faces:
        f.material_index = zone
    return faces


def add_cylinder(bm, radius, depth, segments, centre, axis, zone, rotation=Matrix.Identity(4)):
    """A capped cylinder along `axis` ('Y' or 'Z'). Returns (faces, front cap) where the front cap is the
    cap facing +axis."""
    before = set(bm.faces)
    result = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                                   radius1=radius, radius2=radius, depth=depth)
    verts = result["verts"]
    if axis == 'Y':
        bmesh.ops.rotate(bm, cent=Vector(), matrix=Matrix.Rotation(-math.pi / 2, 4, 'X'), verts=verts)
    faces = [f for f in bm.faces if f not in before]
    direction = Vector((0, 1, 0)) if axis == 'Y' else Vector((0, 0, 1))
    bm.normal_update()
    front = max(faces, key=lambda f: f.normal.dot(direction))
    bmesh.ops.transform(bm, matrix=rotation, verts=verts)
    bmesh.ops.translate(bm, vec=Vector(centre), verts=verts)
    for f in faces:
        f.material_index = zone
    return faces, front


def launcher_matrix():
    """The launcher group's frame: pitched up about the cradle pivot."""
    return (Matrix.Translation(LAUNCHER_PIVOT) @ Matrix.Rotation(LAUNCHER_PITCH, 4, 'X')
            @ Matrix.Translation(-LAUNCHER_PIVOT))


def in_launcher(bm, faces):
    verts = list({v for f in faces for v in f.verts})
    bmesh.ops.transform(bm, matrix=launcher_matrix(), verts=verts)


def recess(bm, face, thickness, depth, zone):
    """Insets a tube's front cap into a ring and pushes the middle back: the open tube mouth."""
    bmesh.ops.inset_individual(bm, faces=[face], thickness=thickness, depth=-depth)
    face.material_index = zone


def build_mesh(lod):
    """LOD 0 full detail (bevels, round tubes), 1 no bevels and fewer segments, 2 a few boxes."""
    bm = bmesh.new()
    bevel = 0.012 if lod == 0 else 0.0
    segments = {0: 24, 1: 12, 2: 8}[lod]

    # turntable base and pedestal
    add_cylinder(bm, 0.17, 0.05, segments, (0, 0, 0.025), 'Z', TAN)
    if lod < 2:
        add_cylinder(bm, 0.08, 0.08, max(8, segments // 2), (0, 0, 0.09), 'Z', TAN)
        # cradle plate and the two yoke arms
        add_box(bm, (0.30, 0.18, 0.04), (0, 0.0, 0.14), TAN, bevel * 0.5)
        for x in (-0.145, 0.145):
            add_box(bm, (0.03, 0.12, 0.12), (x, 0.0, 0.19), TAN, bevel * 0.5)
    else:
        add_box(bm, (0.14, 0.14, 0.10), (0, 0, 0.10), TAN)

    # the launcher: body, two tube mouths, radar panel, sensor
    launcher = add_box(bm, (0.26, 0.46, 0.17), (0, 0.02, 0.25), TAN, bevel)
    if lod == 0:
        # panel lines: two shallow insets on the body's top give the bake creases to darken
        bm.normal_update()
        top = [f for f in launcher if f.normal.z > 0.99]
        if top:
            bmesh.ops.inset_individual(bm, faces=top, thickness=0.02, depth=-0.004)
    if lod < 2:
        for x in (-0.064, 0.064):
            faces, front = add_cylinder(bm, 0.054, 0.04, max(8, segments // 2 + 4), (x, 0.26, 0.25), 'Y', TAN)
            recess(bm, front, 0.012 if lod == 0 else 0.016, 0.03 if lod == 0 else 0.0, DARK)
            launcher += faces
    else:
        launcher += add_box(bm, (0.24, 0.02, 0.12), (0, 0.255, 0.25), DARK)
    panel_rotation = Matrix.Rotation(math.radians(-12.0), 4, 'X')
    launcher += add_box(bm, (0.22, 0.025, 0.12), (0, 0.10, 0.385), PANEL, bevel * 0.5, panel_rotation)
    if lod < 2:
        launcher += add_box(bm, (0.07, 0.07, 0.035), (0.075, -0.12, 0.35), TAN, bevel * 0.5)
        faces, lens = add_cylinder(bm, 0.028, 0.07, max(8, segments // 2), (0.075, -0.12, 0.385), 'Y', TAN)
        lens.material_index = LENS
        launcher += faces
    if lod == 0:
        # cable box at the back
        launcher += add_box(bm, (0.16, 0.06, 0.08), (0, -0.23, 0.24), TAN, bevel * 0.5)
    in_launcher(bm, launcher)

    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.normal_update()
    mesh = bpy.data.meshes.new(f"{NAME}_lod{lod}")
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    return mesh


# ---------------------------------------------------------------------------------------------
# UVs and texture

def zone_materials():
    materials = []
    for zone in (TAN, DARK, LENS, PANEL):
        mat = bpy.data.materials.new(f"bake_zone_{zone}")
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        nodes.clear()
        out = nodes.new("ShaderNodeOutputMaterial")
        emission = nodes.new("ShaderNodeEmission")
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
        colour = nodes.new("ShaderNodeRGB")
        colour.outputs[0].default_value = (*ZONE_COLOURS[zone], 1.0)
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
        links.new(colour.outputs[0], mul1.inputs[6])
        links.new(lift.outputs["Result"], mul1.inputs[7])
        links.new(mul1.outputs[2], mul2.inputs[6])
        links.new(grime.outputs["Result"], mul2.inputs[7])
        links.new(mul2.outputs[2], emission.inputs["Color"])
        links.new(emission.outputs[0], out.inputs["Surface"])
        materials.append(mat)
    return materials


def unwrap_lod0(obj):
    bpy.context.view_layer.objects.active = obj
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.02, area_weight=0.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    uv = obj.data.uv_layers.active
    for loop in uv.data:
        loop.uv = (loop.uv.x * ATLAS_WIDTH, loop.uv.y)


def patch_uvs(mesh, zone_of=None):
    """Each face samples the middle of its zone's flat patch (`zone_of` overrides the zone)."""
    uv = mesh.uv_layers.new(name="UV0")
    for poly in mesh.polygons:
        zone = zone_of if zone_of is not None else poly.material_index
        for li in poly.loop_indices:
            uv.data[li].uv = (PATCH_U, PATCH_V[zone])


def to_srgb(c):
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def bake_texture(obj):
    image = bpy.data.images.new(f"{NAME}_c", TEXTURE_SIZE, TEXTURE_SIZE, alpha=True)
    image.colorspace_settings.name = 'sRGB'
    image.alpha_mode = 'CHANNEL_PACKED'            # alpha is the gloss map, not transparency
    for mat in obj.data.materials:
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        mat.node_tree.nodes.active = node
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 64
    scene.render.bake.margin = 4
    bpy.context.view_layer.objects.active = obj
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.ops.object.bake(type='EMIT')

    # flat patches for the far LODs and the wreck, and the gloss in alpha
    pixels = list(image.pixels)
    size = TEXTURE_SIZE

    def put(x, y, rgba):
        i = (y * size + x) * 4
        pixels[i:i + 4] = rgba

    for zone, v in PATCH_V.items():
        rgb = BURNT if zone == "burnt" else ZONE_COLOURS[zone]
        gloss = 0.02 if zone == "burnt" else ZONE_GLOSS[zone]
        rgb = tuple(to_srgb(c * 0.8) for c in rgb)   # about the baked average (AO and grime darken it)
        for y in range(int((v - PATCH_HALF) * size), int((v + PATCH_HALF) * size)):
            for x in range(int((PATCH_U - PATCH_HALF) * size), int((PATCH_U + PATCH_HALF) * size)):
                put(x, y, (*rgb, gloss))
    # gloss of the baked islands: by colour zone, found by sampling which zone colour a texel is nearest
    for y in range(size):
        for x in range(int(ATLAS_WIDTH * size)):
            i = (y * size + x) * 4
            r, g, b = pixels[i:i + 3]
            if r + g + b < 0.12:
                pixels[i + 3] = ZONE_GLOSS[DARK]
            elif b > r:
                pixels[i + 3] = ZONE_GLOSS[LENS]
            else:
                pixels[i + 3] = ZONE_GLOSS[TAN]
    image.pixels = pixels
    image.update()
    return image


def bf2_material(image):
    mat = bpy.data.materials.new(NAME)
    mat.bf2_shader = 'BUNDLEDMESH'
    mat.bf2_use_colormapgloss = True
    if mat.bf2_technique != 'ColormapGloss':
        mat.bf2_technique_typein_mode = True
        mat.bf2_technique = 'ColormapGloss'
    mat.texture_slot_0 = TEXTURE_GAME_PATH
    mat.is_bf2_material = True
    return mat


def preview_material(image):
    """Plain textured shading for the preview renders (the BF2 material's own nodes need the mod path)."""
    mat = bpy.data.materials.new(f"{NAME}_preview")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.7
    return mat


# ---------------------------------------------------------------------------------------------
# Scene

def new_object(name, data=None, parent=None):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    if parent:
        obj.parent = parent
    return obj


def finish_lod(obj, material):
    mesh = obj.data
    for poly in mesh.polygons:
        poly.material_index = 0
    mesh.materials.clear()
    mesh.materials.append(material)
    group = obj.vertex_groups.new(name="mesh1")
    group.add([v.index for v in mesh.vertices], 1.0, 'REPLACE')
    mesh.set_sharp_from_angle(angle=math.radians(35.0))


def build_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)

    # LOD0 is unwrapped and baked with its colour zones, then everything gets the one BF2 material.
    lod0 = new_object("bake_lod0", build_mesh(0))
    for mat in zone_materials():
        lod0.data.materials.append(mat)
    unwrap_lod0(lod0)
    lod0.data.uv_layers.active.name = "UV0"
    image = bake_texture(lod0)
    material = bf2_material(image)

    root = new_object(f"BundledMesh_{NAME}")
    geoms = []
    for g in range(3):
        geoms.append(new_object(f"G{g}__{NAME}", None, root))

    def lod_object(geom, lod, mesh):
        obj = new_object(f"G{geom}L{lod}__{NAME}", mesh, geoms[geom])
        finish_lod(obj, material)
        return obj

    lod_object(0, 0, lod0.data.copy())                 # 1st person
    lod_object(1, 0, lod0.data.copy())                 # 3rd person
    for lod in (1, 2):
        mesh = build_mesh(lod)
        patch_uvs(mesh)
        lod_object(1, lod, mesh)
    wreck = build_mesh(1)                              # wreck: the middle LOD, burnt
    patch_uvs(wreck, "burnt")
    lod_object(2, 0, wreck)
    bpy.data.objects.remove(lod0)
    return root, image


def report(root):
    for geom in root.children:
        for lod in geom.children:
            tris = sum(len(p.vertices) - 2 for p in lod.data.polygons)
            dims = lod.dimensions
            print(f"[ironfist] {lod.name}: {tris} tris, {dims.x:.2f} x {dims.y:.2f} x {dims.z:.2f} m")


def render_previews(folder, root, image):
    os.makedirs(folder, exist_ok=True)
    shown = None
    for geom in root.children:
        for lod in geom.children:
            lod.hide_render = lod.name != f"G1L0__{NAME}"
            if not lod.hide_render:
                shown = lod
    game_material = shown.data.materials[0]
    shown.data.materials[0] = preview_material(image)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 32
    scene.render.resolution_x = 640
    scene.render.resolution_y = 480
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("preview")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.35, 0.4, 0.45, 1.0)
    scene.world = world
    sun = new_object("sun", bpy.data.lights.new("sun", 'SUN'))
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    camera = new_object("camera", bpy.data.cameras.new("camera"))
    camera.data.lens = 50
    scene.camera = camera
    target = Vector((0, 0, 0.22))
    views = {"front_left": (-1.0, 1.3, 0.8), "rear_right": (1.1, -1.2, 0.7),
             "side": (1.6, 0.05, 0.3), "top": (0.01, 0.0, 1.8)}
    for name, position in views.items():
        camera.location = Vector(position)
        direction = target - camera.location
        camera.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = os.path.join(folder, f"ironfist_{name}.png")
        bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(camera)
    bpy.data.objects.remove(sun)
    shown.data.materials[0] = game_material
    for geom in root.children:
        for lod in geom.children:
            lod.hide_render = False


def export(root, image):
    from bl_ext.user_default.io_scene_bf2.core.mesh import export_mesh
    from bl_ext.user_default.io_scene_bf2.core.utils import save_img_as_dds
    os.makedirs(OUT, exist_ok=True)
    export_mesh(root, os.path.join(OUT, f"{NAME}.bundledmesh"), mesh_type='BundledMesh',
                texture_paths=[], save_backfaces=True, apply_modifiers=True, triangulate=True)
    save_img_as_dds(image, os.path.join(OUT, f"{NAME}_c.dds"), compression='DXT5')
    image.filepath_raw = os.path.join(OUT, f"{NAME}_c.png")
    image.file_format = 'PNG'
    image.save()
    print(f"[ironfist] wrote {OUT}")


def main():
    previews = args()
    root, image = build_scene()
    report(root)
    if previews:
        render_previews(previews, root, image)
    export(root, image)
    image.pack()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "ironfist.blend"))


main()
