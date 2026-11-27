"""Integration tests for modo_passes. Run:
blender.exe -b <test.blend> --python tests/run_tests.py
The .blend must be produced by tests/build_test_scene.py (add-on enabled, group G1
with passes Red / Light / Morph).
"""
import os
import sys

import bpy

bpy.ops.preferences.addon_enable(module="modo_passes")
from modo_passes import engine, properties

FAILURES = []
CHECKS = 0


def check(cond, label):
    global CHECKS
    CHECKS += 1
    if cond:
        print(f"  ok  {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL  {label}")


def section(fn):
    print(f"\n== {fn.__name__} ==")
    try:
        fn()
    except Exception as e:
        FAILURES.append(f"{fn.__name__} raised {e!r}")
        print(f"FAIL  {fn.__name__} raised {e!r}")


scene = bpy.context.scene
mp = scene.mp_passes
cube = bpy.data.objects["Cube"]
lumigon = bpy.data.objects["Lumigon"]
locator = bpy.data.objects["Locator"]
lumi_mat = bpy.data.materials["LumiMat"]
env_node = next(n for n in lumi_mat.node_tree.nodes if n.type == 'TEX_ENVIRONMENT')
emit_node = next(n for n in lumi_mat.node_tree.nodes if n.type == 'EMISSION')
_strength_idx = emit_node.inputs.find("Strength")
strength_path = f'node_tree.nodes["{emit_node.name}"].inputs[{_strength_idx}].default_value'
image_path = f'node_tree.nodes["{env_node.name}"].image'
group = properties.get_group(scene, "G1")


def t_setup_state():
    check(group is not None and len(group.passes) == 3, "group G1 with 3 passes exists")
    check(mp.active_pass_name == "", "no pass active at load")
    check(cube.material_slots[0].material.name == "MatBlue", "setup: cube material MatBlue")
    check(tuple(locator.location) == (0.0, 0.0, 0.0), "setup: locator at origin")
    check(abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6, "setup: emission strength 1")
    check(env_node.image.name == "HDR_A", "setup: env image HDR_A")
    check(lumigon.scale[0] == 1.0 and lumigon.scale[1] == 1.0, "setup: lumigon scale 1,1")


def t_enter_exit():
    engine.enter_pass(scene, "G1", "Red")
    check(cube.material_slots[0].material.name == "MatRed", "enter Red: material swapped")
    engine.exit_pass(scene)
    check(cube.material_slots[0].material.name == "MatBlue", "exit Red: setup restored")
    check(mp.active_pass_name == "", "active cleared after exit")


def t_discard_apply():
    engine.enter_pass(scene, "G1", "Light")
    check(abs(emit_node.inputs["Strength"].default_value - 5.0) < 1e-6, "enter Light: strength 5")
    check(env_node.image.name == "HDR_B", "enter Light: HDR_B")
    check(tuple(locator.location) == (2.0, 0.0, 3.0), "enter Light: locator moved")
    # edit then discard -> back to pass-entry state
    emit_node.inputs["Strength"].default_value = 9.0
    engine.discard_edits(scene)
    check(abs(emit_node.inputs["Strength"].default_value - 5.0) < 1e-6, "discard: strength back to 5")
    # edit then apply -> delta stored
    emit_node.inputs["Strength"].default_value = 9.0
    engine.apply_edits(scene)
    p = properties.get_pass(group, "Light")
    ov = next((o for o in p.overrides if o.path == strength_path), None)
    check(ov is not None and abs(engine.deserialize_value(ov.value_json) - 9.0) < 1e-6,
          "apply: strength override updated to 9")
    check(ov is not None and abs(engine.deserialize_value(ov.setup_json) - 1.0) < 1e-6,
          "apply: setup value preserved (1)")
    engine.exit_pass(scene)
    check(abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6, "exit Light: setup strength restored")
    check(env_node.image.name == "HDR_A", "exit Light: HDR_A restored")
    check(tuple(locator.location) == (0.0, 0.0, 0.0), "exit Light: locator restored")
    # re-enter must show applied value 9, not 5
    engine.enter_pass(scene, "G1", "Light")
    check(abs(emit_node.inputs["Strength"].default_value - 9.0) < 1e-6, "re-enter Light: applied value 9")
    engine.exit_pass(scene)


def t_auto_add():
    engine.enter_pass(scene, "G1", "Morph")
    lumigon.rotation_euler = (0.0, 0.0, 0.7)
    bpy.context.view_layer.update()  # force depsgraph evaluation -> handler
    engine.apply_edits(scene)
    p = properties.get_pass(group, "Morph")
    ov = next((o for o in p.overrides if o.path == "rotation_euler"), None)
    check(ov is not None, "auto add: new channel rotation_euler captured")
    engine.exit_pass(scene)
    check(abs(lumigon.rotation_euler[2]) < 1e-6, "exit Morph: rotation restored")


def t_batch_render():
    out_dir = bpy.path.abspath(mp.output_dir)
    bpy.ops.mp.render_passes('EXEC_DEFAULT', group_name="G1")
    for name in ("Red", "Light", "Morph"):
        main = os.path.join(out_dir, f"{name}_Combined_0001.png")
        exr = os.path.join(out_dir, f"{name}_Combined_0001.exr")
        check(os.path.isfile(main), f"batch: {name} main still saved")
        check(os.path.isfile(exr), f"batch: {name} file-output EXR saved")
    check(mp.active_pass_name == "", "batch: no pass left active")
    check(cube.material_slots[0].material.name == "MatBlue", "batch: setup material restored")
    check(abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6, "batch: setup strength restored")


def t_extra_pass_socket():
    vl = scene.view_layers[0]
    vl.use_pass_diffuse_direct = True
    bpy.ops.mp.render_passes('EXEC_DEFAULT', group_name="G1")
    out_dir = bpy.path.abspath(mp.output_dir)
    exr = os.path.join(out_dir, "Red_DiffDir_0001.exr")
    check(os.path.isfile(exr), "batch: DiffDir slot written when pass enabled")
    vl.use_pass_diffuse_direct = False


def _make_pass(group_name, pass_name, edits):
    """Create a pass via the normal lifecycle; edits = callable(scene)."""
    g = properties.get_group(scene, group_name)
    if g is None:
        g = mp.groups.add()
        g.name = group_name
    if properties.get_pass(g, pass_name) is None:
        p = g.passes.add()
        p.name = pass_name
    engine.enter_pass(scene, group_name, pass_name)
    edits()
    bpy.context.view_layer.update()
    engine.apply_edits(scene)
    engine.exit_pass(scene, apply=False)
    return g


def t_mix():
    sun = next(o for o in scene.objects if o.type == 'LIGHT')
    g2 = _make_pass("Handles", "H1", lambda: setattr(sun.data, "energy", 3.0))
    _make_pass("Handles", "H2", lambda: setattr(sun.data, "energy", 5.0))
    check(abs(sun.data.energy - 2.0) < 1e-6, "mix setup: sun energy restored")
    group.mix_enabled = True
    g2.mix_enabled = True
    properties.get_pass(group, "Morph").render_enabled = False
    combos = properties.mix_combos(scene)
    check(properties.mix_count(scene) == 4, "mix: 2x2 product count")
    check(combos[0] == (("G1", "Red"), ("Handles", "H1"))
          and combos[-1] == (("G1", "Light"), ("Handles", "H2")),
          "mix: product order (group order, pass order)")
    # stacked entry: Light (strength 9 after t_discard_apply) + H1 (sun 3)
    ok = engine.enter_combo(scene, [("G1", "Light"), ("Handles", "H1")])
    check(ok and engine.combo_active(scene), "mix: enter_combo active")
    check(abs(emit_node.inputs["Strength"].default_value - 9.0) < 1e-6
          and env_node.image.name == "HDR_B"
          and abs(sun.data.energy - 3.0) < 1e-6,
          "mix: both passes' deltas applied together")
    engine.exit_combo(scene)
    check(not engine.combo_active(scene)
          and abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6
          and env_node.image.name == "HDR_A"
          and abs(sun.data.energy - 2.0) < 1e-6
          and cube.material_slots[0].material.name == "MatBlue",
          "mix: exit_combo restores full Setup")
    # batch product render
    bpy.ops.mp.render_mix('EXEC_DEFAULT')
    out_dir = bpy.path.abspath(mp.output_dir)
    for label in ("Red_H1", "Red_H2", "Light_H1", "Light_H2"):
        check(os.path.isfile(os.path.join(out_dir, f"{label}_Combined_0001.png")),
              f"mix batch: {label} still saved")
    check(os.path.isfile(os.path.join(out_dir, "Light_H2_Combined_0001.exr")),
          "mix batch: file-output EXR saved")
    check(not os.path.isfile(os.path.join(out_dir, "Morph_H1_Combined_0001.png")),
          "mix batch: disabled pass excluded")
    check(mp.active_pass_name == "" and not engine.combo_active(scene)
          and abs(sun.data.energy - 2.0) < 1e-6
          and abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6,
          "mix batch: Setup restored, nothing active")
    g2.mix_enabled = False


def t_mix_conflict():
    g3 = _make_pass("Finishes", "F1",
                    lambda: setattr(emit_node.inputs["Strength"], "default_value", 7.0))
    combo = [("G1", "Light"), ("Finishes", "F1")]
    check(engine.combo_conflicts(scene, combo) >= 1, "conflict: shared channel detected")
    engine.enter_combo(scene, combo)
    check(abs(emit_node.inputs["Strength"].default_value - 7.0) < 1e-6,
          "conflict: later group wins (7 over Light's 9)")
    engine.exit_combo(scene)
    check(abs(emit_node.inputs["Strength"].default_value - 1.0) < 1e-6,
          "conflict: Setup restored after conflicting combo")
    group.mix_enabled = True
    g3.mix_enabled = True
    check(properties.mix_count(scene) == 2, "conflict batch: 2x1 product count")
    bpy.ops.mp.render_mix('EXEC_DEFAULT')
    out_dir = bpy.path.abspath(mp.output_dir)
    for label in ("Red_F1", "Light_F1"):
        check(os.path.isfile(os.path.join(out_dir, f"{label}_Combined_0001.png")),
              f"conflict batch: {label} still saved")
    group.mix_enabled = False
    g3.mix_enabled = False
    properties.get_pass(group, "Morph").render_enabled = True


def t_rename():
    engine.enter_pass(scene, "G1", "Red")
    bpy.ops.mp.group_rename('EXEC_DEFAULT', new_name="Backplates")
    check(properties.get_group(scene, "Backplates") is not None
          and properties.get_group(scene, "G1") is None, "rename: group renamed")
    check(mp.active_group_name == "Backplates" and mp.active_pass_name == "Red",
          "rename: active group reference updated, pass not exited")
    check(cube.material_slots[0].material.name == "MatRed",
          "rename: pass deltas still applied")
    bpy.ops.mp.pass_rename('EXEC_DEFAULT', new_name="BP_Red")
    check(mp.active_pass_name == "BP_Red", "rename: active pass reference updated")
    engine.exit_pass(scene)
    check(cube.material_slots[0].material.name == "MatBlue",
          "rename: exit restored Setup")
    engine.enter_pass(scene, "Backplates", "BP_Red")
    check(cube.material_slots[0].material.name == "MatRed",
          "rename: re-enter by new names works")
    engine.exit_pass(scene)
    bpy.ops.mp.pass_rename('EXEC_DEFAULT', new_name="BP_Red", pass_name="Light")
    g = properties.get_group(scene, "Backplates")
    check(properties.get_pass(g, "BP_Red.001") is not None,
          "rename: collision uniquified (.001)")
    # restore original names
    bpy.ops.mp.pass_rename('EXEC_DEFAULT', new_name="Light", pass_name="BP_Red.001")
    bpy.ops.mp.pass_rename('EXEC_DEFAULT', new_name="Red", pass_name="BP_Red")
    bpy.ops.mp.group_rename('EXEC_DEFAULT', new_name="G1")
    g1 = properties.get_group(scene, "G1")
    check(g1 is not None and len(g1.passes) == 3, "rename: original names restored")


for fn in (t_setup_state, t_enter_exit, t_discard_apply, t_auto_add,
           t_batch_render, t_extra_pass_socket, t_mix, t_mix_conflict, t_rename):
    section(fn)

print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
if FAILURES:
    print("FAILED:", *FAILURES, sep="\n  - ")
    sys.exit(1)
print("ALL TESTS PASSED")
