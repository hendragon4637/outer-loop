"""Blender 4+/5+ safe, static source-model preview script.

Invoked with Blender --background --factory-startup --disable-autoexec.
Never executes scripts from acquired assets. The supervisor supplies time
and resource limits; output is an unreviewed native preview, not an exemplar.
"""
import argparse
import sys

import bpy
from mathutils import Vector


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    return parser.parse_args(argv)


def import_model(file):
    path = str(file)
    lower = path.lower()
    if lower.endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    elif lower.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    elif lower.endswith(".obj"):
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=path)
        else:
            bpy.ops.import_scene.obj(filepath=path)
    else:
        raise ValueError("unsupported model format")


def setup_camera(objects):
    locations = [obj.matrix_world @ Vector(corner)
                 for obj in objects for corner in obj.bound_box]
    if not locations:
        raise ValueError("source model contains no visible meshes")
    mins = Vector([min(p[i] for p in locations) for i in range(3)])
    maxs = Vector([max(p[i] for p in locations) for i in range(3)])
    center = (mins + maxs) / 2
    radius = max((maxs - mins).length, 0.1)
    bpy.ops.object.camera_add(location=center + Vector((1.6, -2.1, 1.3)) * radius)
    camera = bpy.context.object
    direction = center - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(radius * 1.8, 1.0)
    bpy.context.scene.camera = camera
    return center, radius


def setup_lighting(center, radius):
    positions = [(2, -3, 5, 850), (-3, 1, 2, 550), (1, 3, 4, 600)]
    for x, y, z, watts in positions:
        bpy.ops.object.light_add(type="AREA",
                                 location=center + Vector((x, y, z)) * radius)
        obj = bpy.context.object
        obj.data.energy = watts
        obj.data.shape = "DISK"
        obj.data.size = radius * 2
        obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()


def main():
    args = parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import_model(args.input)
    meshes = [x for x in bpy.context.scene.objects if x.type == "MESH"]
    if not meshes:
        raise RuntimeError("No imported meshes; cannot claim native visual proof")
    center, radius = setup_camera(meshes)
    setup_lighting(center, radius)
    scene = bpy.context.scene
    try:
        scene.render.engine = "BLENDER_EEVEE"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = 960
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = args.output
    scene.render.film_transparent = False
    if scene.world:
        scene.world.color = (0.16, 0.16, 0.16)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
