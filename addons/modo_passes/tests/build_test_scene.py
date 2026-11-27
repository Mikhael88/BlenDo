"""Headless builder for the modo_passes integration test scene.

Usage:
    blender.exe -b --factory-startup --python tests/build_test_scene.py -- <out.blend>

Builds: camera, sun, cube with MatRed/MatBlue, the "Lumigon" emission plane rig
(environment texture -> emission, HDR_A, shape key "Circle", Child Of "Locator")
and the pass group "G1" with the passes "Red", "Light" and "Morph" created
through the engine lifecycle (enter_pass -> RNA edits -> apply_edits ->
exit_pass), then saves a 32x32, 1-sample Cycles .blend.
"""

import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

# Filled in once the add-on is enabled (properties/engine need registration).
engine = None
properties = None


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _output_path():
    argv = list(getattr(sys, "argv", []))
    if "--" in argv:
        rest = argv[argv.index("--") + 1:]
        if rest:
            return os.path.abspath(os.path.expanduser(rest[0]))
    return ""


def _clear_scene(scene):
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for collection in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras,
                       bpy.data.lights, bpy.data.node_groups):
        for block in list(collection):
            if not block.users:
                collection.remove(block)


def _principled_material(name, color):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.diffuse_color = color
    tree = material.node_tree
    node = next((n for n in tree.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
    if node is not None:
        try:
            node.inputs["Base Color"].default_value = color
        except (KeyError, TypeError):
            pass
    return material


def _emission_material(name, image):
    """Environment texture -> Emission -> Output, returns (material, nodes)."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.location = (400.0, 0.0)

    emission = tree.nodes.new("ShaderNodeEmission")
    emission.name = "Emission"
    emission.location = (120.0, 0.0)
    try:
        emission.inputs["Strength"].default_value = 1.0
    except (KeyError, TypeError):
        pass

    environment = tree.nodes.new("ShaderNodeTexEnvironment")
    environment.name = "Environment Texture"
    environment.location = (-180.0, 0.0)
    environment.image = image

    tree.links.new(environment.outputs["Color"], emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material, environment, emission


def _generated_image(name, color):
    image = bpy.data.images.new(name, 64, 64, alpha=True, float_buffer=True)
    try:
        image.pixels.foreach_set(list(color) * (64 * 64))
        image.update()
    except (AttributeError, TypeError, ValueError):
        pass
    return image


# ---------------------------------------------------------------------------
# rig
# ---------------------------------------------------------------------------


def _build_rig(scene, mat_blue, mat_red, lumigon_material):
    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (7.0, -7.0, 5.0)
    camera.rotation_euler = (math.radians(63.0), 0.0, math.radians(45.0))
    scene.camera = camera

    sun_data = bpy.data.lights.new("Sun", 'SUN')
    sun_data.energy = 2.0
    sun = bpy.data.objects.new("Sun", sun_data)
    scene.collection.objects.link(sun)
    sun.location = (0.0, 0.0, 10.0)

    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 0.0))
    cube = bpy.context.view_layer.objects.active
    cube.name = "Cube"
    cube.data.name = "Cube"
    cube.data.materials.append(mat_blue)
    cube.data.materials.append(mat_red)

    bpy.ops.mesh.primitive_plane_add(size=2.0, location=(0.0, 3.0, 1.0))
    lumigon = bpy.context.view_layer.objects.active
    lumigon.name = "Lumigon"
    lumigon.data.name = "Lumigon"
    lumigon.data.materials.append(lumigon_material)

    if not lumigon.data.shape_keys:
        lumigon.shape_key_add(name="Basis", from_mix=False)
    circle = lumigon.shape_key_add(name="Circle", from_mix=False)
    for index in range(min(4, len(circle.data))):
        circle.data[index].co = circle.data[index].co + Vector((0.35, 0.0, 0.5))
    # Blender 5.3 creates new shape keys with value 1.0; normalize Setup to 0
    for kb in lumigon.data.shape_keys.key_blocks:
        kb.value = 0.0

    locator = bpy.data.objects.new("Locator", None)
    scene.collection.objects.link(locator)
    locator.empty_display_type = 'PLAIN_AXES'
    locator.location = (0.0, 0.0, 0.0)

    constraint = lumigon.constraints.new('CHILD_OF')
    constraint.name = "Child Of"
    constraint.target = locator
    constraint.inverse_matrix = Matrix.Identity(4)
    lumigon.scale = (1.0, 1.0, 1.0)

    return cube, lumigon, locator


# ---------------------------------------------------------------------------
# passes
# ---------------------------------------------------------------------------


def _make_group(scene, name):
    props = scene.mp_passes
    group = properties.get_group(scene, name)
    if group is None:
        group = props.groups.add()
        group.name = name
    return group


def _make_pass(group, name):
    item = properties.get_pass(group, name)
    if item is None:
        item = group.passes.add()
        item.name = name
    item.render_enabled = True
    return item


def _commit(scene, item):
    """Capture the pending edits as overrides, then restore the Setup values."""
    view_layer = getattr(bpy.context, "view_layer", None)
    if view_layer is not None:
        view_layer.update()
    engine.apply_edits(scene)
    engine.exit_pass(scene, apply=False)
    if not len(item.overrides):
        sys.stderr.write("ERROR: pass '%s' captured no overrides\n" % item.name)


def _verify_setup(cube, lumigon, locator, environment, emission, mat_blue, image_a):
    """Warn when the pass edits did not leave the base ("Setup") state behind."""
    problems = []
    if not cube.material_slots or cube.material_slots[0].material is not mat_blue:
        problems.append("cube material is not MatBlue")
    if tuple(round(value, 6) for value in locator.location) != (0.0, 0.0, 0.0):
        problems.append("locator is not at the origin")
    try:
        if abs(emission.inputs["Strength"].default_value - 1.0) > 1e-6:
            problems.append("emission strength is not 1.0")
    except (KeyError, TypeError):
        problems.append("emission strength channel missing")
    if environment.image is not image_a:
        problems.append("environment image is not HDR_A")
    if tuple(round(value, 6) for value in lumigon.scale) != (1.0, 1.0, 1.0):
        problems.append("lumigon scale is not (1, 1, 1)")
    key = lumigon.data.shape_keys.key_blocks.get("Circle") if lumigon.data.shape_keys else None
    if key is not None and abs(key.value) > 1e-6:
        problems.append("shape key 'Circle' value is not 0")
    for problem in problems:
        sys.stderr.write("ERROR: setup not restored after pass edits: %s\n" % problem)


def _build_passes(scene, cube, locator, lumigon, environment, emission,
                  mat_red, mat_blue, image_a, image_b):
    group = _make_group(scene, "G1")

    item = _make_pass(group, "Red")
    engine.enter_pass(scene, "G1", "Red")
    cube.material_slots[0].material = mat_red
    _commit(scene, item)

    item = _make_pass(group, "Light")
    engine.enter_pass(scene, "G1", "Light")
    locator.location = Vector((2.0, 0.0, 3.0))
    emission.inputs["Strength"].default_value = 5.0
    environment.image = image_b
    _commit(scene, item)

    item = _make_pass(group, "Morph")
    engine.enter_pass(scene, "G1", "Morph")
    lumigon.data.shape_keys.key_blocks["Circle"].value = 1.0
    lumigon.scale = Vector((2.0, 0.5, 1.0))
    _commit(scene, item)

    _verify_setup(cube, lumigon, locator, environment, emission, mat_blue, image_a)

    props = scene.mp_passes
    props.active_group_name = group.name
    props.group_index = 0
    props.active_pass_name = ""
    group.pass_index = 0


def _setup_render(scene):
    scene.render.engine = 'CYCLES'
    scene.render.resolution_x = 32
    scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.frame_start = 1
    scene.frame_end = 1
    try:
        scene.cycles.samples = 1
        scene.cycles.use_denoising = False
    except AttributeError:
        pass
    scene.frame_set(1)


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def main():
    global engine, properties

    out_path = _output_path()
    if not out_path:
        sys.stderr.write("ERROR: missing output path, expected '-- <out.blend>'\n")
        return 1

    try:
        bpy.ops.preferences.addon_enable(module="modo_passes")
    except Exception as exc:
        sys.stderr.write("ERROR: cannot enable modo_passes: %s\n" % exc)
        return 1

    from modo_passes import engine as engine_module
    from modo_passes import properties as properties_module
    engine = engine_module
    properties = properties_module

    scene = bpy.context.scene
    _clear_scene(scene)

    image_a = _generated_image("HDR_A", (1.0, 0.45, 0.12, 1.0))
    image_b = _generated_image("HDR_B", (0.1, 0.35, 1.0, 1.0))

    mat_blue = _principled_material("MatBlue", (0.05, 0.15, 0.85, 1.0))
    mat_red = _principled_material("MatRed", (0.85, 0.06, 0.05, 1.0))
    lumigon_material, environment, emission = _emission_material("LumiMat", image_a)

    cube, lumigon, locator = _build_rig(scene, mat_blue, mat_red, lumigon_material)
    _build_passes(scene, cube, locator, lumigon, environment, emission,
                  mat_red, mat_blue, image_a, image_b)
    _setup_render(scene)

    folder = os.path.dirname(out_path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    return 0


if __name__ == "__main__":
    _status = main()
    if _status:
        sys.exit(_status)
