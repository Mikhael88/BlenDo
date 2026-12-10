# Headless behavior test. Invoked by tools/check_all.py after suite registration.
import ctypes
import importlib.util
import pathlib
import tempfile

import bpy


_drawing_path = pathlib.Path(__file__).with_name("drawing.py")
_spec = importlib.util.spec_from_file_location("outliner_task_color_drawing_test", _drawing_path)
drawing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drawing)

assert ctypes.sizeof(drawing._TreeStoreElem) == 16
assert ctypes.sizeof(drawing._SpaceOutlinerRuntime) == 32
assert ctypes.sizeof(drawing._TreeElement) == 96
assert drawing._TreeElement.xs.offset == 48
assert drawing._TreeElement.ys.offset == 52
assert drawing._TreeElement.store_elem.offset == 56
assert drawing._TreeElement.idcode.offset == 70

PROPERTY = "outliner_task_color"
objects = [bpy.data.objects[name] for name in ("Camera", "Cube", "Light")]
original_colors = {obj.name: tuple(obj.color) for obj in objects}
bpy.ops.object.select_all(action='DESELECT')
for obj in objects:
    obj.select_set(True)
bpy.context.view_layer.objects.active = bpy.data.objects["Cube"]
assert bpy.ops.outliner.task_color_set(color='COLOR_04') == {'FINISHED'}
assert all(obj[PROPERTY] == 3 for obj in objects)
assert drawing._tag(bpy.data.objects["Cube"]) == 3

bpy.ops.object.select_all(action='DESELECT')
camera = bpy.data.objects["Camera"]
camera.select_set(True)
bpy.context.view_layer.objects.active = camera
assert bpy.ops.outliner.task_color_set(color='COLOR_01') == {'FINISHED'}
assert camera[PROPERTY] == 0
assert bpy.data.objects["Cube"][PROPERTY] == 3
assert all(tuple(obj.color) == original_colors[obj.name] for obj in objects)

cube = bpy.data.objects["Cube"]
cube[PROPERTY] = True
assert drawing._tag(cube) is None
cube[PROPERTY] = 99
assert drawing._tag(cube) is None
cube[PROPERTY] = 3
assert drawing._tag(cube) == 3

with tempfile.TemporaryDirectory(prefix="blendo-task-color-") as temp_dir:
    blend_path = pathlib.Path(temp_dir) / "task-color.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    camera.pop(PROPERTY)
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    assert bpy.context.active_object[PROPERTY] == 0

assert bpy.ops.outliner.task_color_set(color='NONE') == {'FINISHED'}
assert PROPERTY not in bpy.context.active_object
assert drawing._tag(bpy.context.active_object) is None
mod.var = "OUTLINER_TASK_COLOR_SELFTEST: PASS"
