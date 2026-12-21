"""Build the editable Blender source and GLB for Atmos's Lantern Lake."""

import math
import random
from pathlib import Path

import bpy
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
rng = random.Random(77)
R = rng.uniform
sin, cos, pi = math.sin, math.cos, math.pi
mats = {}
groups = {}


def paint(color):
    if color not in mats:
        m = bpy.data.materials.new(color)
        m.diffuse_color = tuple((int(color[i : i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4)) + (1,)
        m.roughness = 0.87
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = m.diffuse_color
        bsdf.inputs["Roughness"].default_value = 0.8
        if color == glow:
            bsdf.inputs["Emission Color"].default_value = (0.17, 0.056, 0.002, 1)
            bsdf.inputs["Emission Strength"].default_value = 1
        mats[color] = m
    return mats[color]


def geo(points, faces, color, group="Architecture"):
    verts, polys, colors = groups.setdefault(group, ([], [], []))
    base = len(verts)
    verts.extend(points)
    polys.extend(tuple(idx + base for idx in f) for f in faces)
    colors.extend([color] * len(faces))


def box(x, y, z, w, d, h, color, g="Architecture"):
    points = [
        (x + i * w / 2, y + j * d / 2, z + k * h / 2)
        for k in [-1, 1]
        for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    ]
    geo(
        points,
        [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
        color,
        g,
    )


def pole(p, q, r, s, color, g="Architecture", n=8):
    p, q = Vector(p), Vector(q)
    direction = (q - p).normalized()
    a = direction.orthogonal().normalized()
    b = direction.cross(a)
    verts = [
        v + (a * cos(i * 2 * pi / n) + b * sin(i * 2 * pi / n)) * width
        for v, width in [(p, r), (q, s)]
        for i in range(n)
    ]
    faces = [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)] + [
        tuple(reversed(range(n))),
        tuple(range(n, 2 * n)),
    ]
    geo(verts, faces, color, g)


def stone(x, y, z, w, d, h, c, g="Shore", n=8):
    verts = []
    for level, r in [(-0.48, 0.86), (0.19, 1), (0.52, 0.67)]:
        for i in range(n):
            angle = 2 * pi * i / n
            a = r * R(0.78, 1.14)
            verts.append((x + w * a * cos(angle), y + d * a * sin(angle), z + h * (level + R(-0.08, 0.08))))
    faces = [(j + i, j + (i + 1) % n, j + (i + 1) % n + n, j + i + n) for j in (0, n) for i in range(n)]
    faces += [tuple(range(2 * n, 3 * n)), tuple(reversed(range(n)))]
    geo(verts, faces, c, g)


dark = "25223c"
tile = "323251"
red = "dc4020"
gold = "f7a839"
wood = "723138"
glow = "ffa23b"
pinecolors = ["183648", "244553", "1c4546", "2e5144"]
stones = ["494559", "55506c", "767085", "464660", "a48076"]


def pine(x, y, z, h):
    pole((x, y, z), (x, y, z + h), 0.04 * h, 0.004 * h, wood, "Forest", 6)
    c = rng.choice(pinecolors)
    for j in range(5):
        p = j / 5.0
        v = z + h * (0.22 + p * 0.69)
        size = h * (0.23 - 0.13 * p)
        pole((x, y, v), (x, y, v + h * (0.38 - 0.10 * p)), size, 0.01, c, "Wind_Pines", 7)
        for k in range(3):
            a = R(0, 6.28)
            stone(
                x + cos(a) * size * 0.65,
                y + sin(a) * size * 0.65,
                v + 0.04 * h,
                size * 0.52,
                size * 0.48,
                0.14 * h,
                c,
                "Wind_Pines",
                5,
            )


def cast_light(x, y, z, power):
    source = bpy.data.lights.new("Paper lantern", type="POINT")
    source.energy = power
    source.color = (1.0, 0.29, 0.056)
    obj = bpy.data.objects.new("Lantern glow", source)
    obj.location = (x, y, z)
    bpy.context.collection.objects.link(obj)


def lantern(x, y, z, s):
    if s > 0.7:
        cast_light(x, y, z + s * 1.05, 52 * s * s)
    for center, w, d, h, c in [
        (0.15, 0.74, 0.74, 0.3, tile),
        (0.46, 0.34, 0.34, 0.55, dark),
        (0.76, 0.66, 0.66, 0.15, tile),
        (1.08, 0.48, 0.48, 0.52, glow),
        (1.4, 0.83, 0.83, 0.13, dark),
    ]:
        box(
            x,
            y,
            z + center * s,
            w * s,
            d * s,
            h * s,
            c,
            "Light_Lanterns" if c == glow else "Lantern frames",
        )
    for a in [-1, 1]:
        for b in [-1, 1]:
            box(x + a * 0.232 * s, y + b * 0.232 * s, z + 1.07 * s, 0.046 * s, 0.046 * s, 0.56 * s, dark)
    pole((x, y, z + 1.45 * s), (x, y, z + 1.85 * s), s * 0.53, s * 0.05, tile, n=4)
    pole((x, y, z + 1.82 * s), (x, y, z + 1.96 * s), s * 0.085, s * 0.01, gold, n=6)


def roof(x, y, z, r):
    for j in range(4):
        a = j * pi * 0.5

        def pt(u, t, dz=0, a=a):
            b = r * (1 - t * 0.84)
            return (
                x + cos(a) * b - sin(a) * b * u,
                y + sin(a) * b + cos(a) * b * u,
                z + r * (0.44 * t**1.6 + 0.15 * abs(u) ** 3 * (1.0 - t) + dz),
            )

        for k in range(18):
            u, v = k / 9 - 1, (k + 1) / 9 - 1
            for t in [0, 0.25, 0.5, 0.75]:
                geo(
                    [pt(u, t), pt(v, t), pt(v, t + 0.25), pt(u, t + 0.25)],
                    [(0, 1, 2, 3)],
                    tile,
                    "Temple roofs",
                )
                if k % 2 == 0:
                    pole(pt(u, t, 0.006), pt(u, t + 0.25, 0.006), 0.022, 0.022, "595171", "Ridge tiles", 5)
            pole(pt(u, 0), pt(v, 0), 0.075, 0.075, dark, n=6)
            pole(pt(u, 0, -0.035), pt(v, 0, -0.035), 0.035, 0.035, red, n=5)
        pole(pt(1, 0), pt(1, 1), 0.085, 0.045, "625973", n=6)


def temple(x, y, z):
    box(x, y, z, 5.0, 4.7, 0.67, tile)
    for j in range(4):
        w = 3.28 - j * 0.42
        a = z + j * 1.52 + 0.28
        box(x, y, a + 0.59, w, w, 1.21, wood)
        for k in range(9):
            u = (k - 4) * w * 0.093
            box(
                x + u,
                y - w * 0.505,
                a + 0.72,
                w * 0.067,
                0.07,
                0.62,
                rng.choice(["ffc158", "ff8730", "e87a3e"]),
                "Light_Shoji",
            )
            box(x + w * 0.505, y + u, a + 0.72, 0.05, w * 0.077, 0.62, glow, "Light_Shoji")
        for k in [-0.47, -0.21, 0.21, 0.47]:
            box(x + k * w, y - w * 0.51, a + 0.6, 0.13, 0.13, 1.34, red)
        for hh in [0.18, 0.38, 1.14]:
            box(x, y, a + hh, w + 0.5, w + 0.5, 0.09, red)
        box(x, y, a + 0.03, w + 1.14, w + 1.1, 0.17, dark)
        for sign in [-1, 1]:
            lantern(x + sign * w * 0.54, y - w * 0.58, a, 0.41)
        roof(x, y, a + 1.3, 3.26 - j * 0.43)
    pole((x, y, z + 6.68), (x, y, z + 9.55), 0.15, 0.012, gold)
    for j in range(6):
        v = z + 7.12 + j * 0.24
        pole((x, y, v), (x, y, v + 0.10), 0.36 - j * 0.035, 0.25 - j * 0.03, dark)


def gate(x, y):
    for sign in [-1, 1]:

        def pos(t, sign=sign):
            return (x + sign * (2.55 - 0.039 * t), y, t)

        pole(pos(-0.42), pos(6.76), 0.35, 0.271, red, n=18)
        pole(pos(-0.50), pos(0.96), 0.43, 0.385, dark, n=14)
        for z in [0.97, 1.06, 5.52, 6.37]:
            pole(pos(z), pos(z + 0.069), 0.393 if z < 2 else 0.337, 0.393 if z < 2 else 0.337, gold, n=16)
        box(pos(6.32)[0], y, 6.32, 0.94, 0.85, 0.25, dark)
        for dy in [-0.78, 0.78]:
            pole((pos(0)[0], y + dy, -0.22), (pos(2)[0], y + dy, 2.18), 0.17, 0.13, red)
            pole((pos(2)[0], y + dy, 2.18), (pos(2)[0], y + dy, 2.38), 0.19, 0.03, tile)
        box(pos(2)[0], y, 1.78, 0.32, 2.16, 0.18, red)
    box(x, y, 5.35, 7.1, 0.36, 0.3, red)
    box(x, y, 6.51, 7.9, 0.62, 0.31, red)
    for k in range(32):
        a, b = k / 16 - 1, (k + 1) / 16 - 1
        for z, d, h, c in [(6.81, 0.73, 0.38, red), (7.12, 0.94, 0.32, dark), (7.29, 0.91, 0.05, "967650")]:
            points = [
                (x + u * 4.12, y + j * d * 0.5, z + h * l * 0.5 + 0.56 * u**4)
                for l in (-1, 1)
                for u, j in [(a, -1), (b, -1), (b, 1), (a, 1)]
            ]
            geo(
                points,
                [(0, 1, 5, 4), (4, 5, 6, 7), (1, 2, 6, 5), (0, 3, 2, 1), (2, 3, 7, 6)],
                c,
                "Gate lintel",
            )
        pole(
            (x + a * 2.4, y - 0.2, 4.64 + 0.57 * a * a),
            (x + b * 2.4, y - 0.2, 4.64 + 0.57 * b * b),
            0.054,
            0.054,
            "d7a068",
            n=5,
        )
    box(x, y - 0.27, 5.98, 0.72, 0.19, 1.29, gold)
    box(x, y - 0.39, 5.98, 0.60, 0.11, 1.13, dark)
    for z in [5.72, 5.96, 6.18]:
        box(x, y - 0.46, z, 0.12, 0.03, 0.14, gold)
    for k in range(-3, 4):
        v = 4.64 + 0.57 * (k / 4) ** 2
        for j in range(3):
            box(x + k * 0.6 + 0.056 * (j % 2), y - 0.26, v - j * 0.125, 0.10, 0.06, 0.15, "f4d6a8")
    for a in [-1, 1]:
        cast_light(x + a * 3.24, y - 0.16, 4.29, 115)
        pole((x + a * 3.24, y, 5.33), (x + a * 3.24, y, 4.65), 0.018, 0.018, dark)
        pole((x + a * 3.24, y, 4.61), (x + a * 3.24, y, 3.95), 0.23, 0.23, "ff8123", "Light_Lanterns", 12)
        for v in [3.87, 4.58]:
            pole((x + a * 3.24, y, v), (x + a * 3.24, y, v + 0.11), 0.28, 0.28, dark)


# Lake, island and mountain ridges
geo([(-66, -28, 0), (66, -28, 0), (66, 78, 0), (-66, 78, 0)], [(0, 1, 2, 3)], "255476", "Water_Lake")
for j, (distance, base, height, c) in enumerate(
    [(65, 7, 15, "8d6180"), (46, 5, 11, "604967"), (33, 3, 7, "494865"), (23, 1, 4, "393852")]
):
    for k in range(38):
        x = (k - 19) * distance * 0.054
        z = (
            base
            + height * (0.4 + 0.26 * sin(k * 0.65 + j * 2.0) + 0.24 * sin(k * 0.29 + j) + R(-0.14, 0.14))
        ) * (0.59 + 0.44 * min(1.0, abs(x + 5) / 18))
        pole(
            (x, distance + R(-1, 1), -1.4),
            (x + R(-2, 2), distance, z),
            distance * 0.19,
            R(0.18, 1.7),
            c,
            "Mountains",
            7,
        )
for i in range(244):
    x = R(-24, 25)
    z = R(1.0, 4.9) * (1 + abs(x) * 0.035)
    pole((x, 20 + R(-2, 2), 0), (x, 20, z), z * 0.22, 0, "28374e", "Distant cedars", 6)
stone(-7.0, 9, 0.30, 7.9, 6.7, 1.68, "394357")
for j in range(69):
    a = R(0, pi * 2)
    stone(
        -7.0 + 7.25 * cos(a),
        9 + 6.05 * sin(a),
        0.22,
        R(0.55, 1.4),
        R(0.45, 1.37),
        R(0.38, 1.99),
        rng.choice(stones),
    )
for j in range(20):
    a = R(0.26, pi * 1.07)
    pine(-7.0 + 5.2 * cos(a), 9 + 3.5 * sin(a), 0.65, R(1.7, 5.3))
temple(-6.85, 8.75, 1.57)
gate(3.25, 4.0)
for x, y, z, s in [
    (-3.6, 4, 1, 0.91),
    (-7.3, 3.8, 1.0, 1.0),
    (-10, 4, 1.1, 0.8),
    (9.5, 1, 0.67, 1.0),
    (-0.1, -5, 0.31, 0.89),
    (5.1, -5, 0.24, 0.9),
]:
    stone(x, y, 0.05, 1.25, 0.95, z * 1.6, rng.choice(stones))
    lantern(x, y, z, s)
for j in range(10):
    y = -11.6 + j * 1.39
    x = 2.6 + sin(j * 0.56) * 0.48
    stone(x, y, 0.026, 1.28 - 0.046 * j, 0.64, 0.35, "665566")
for i in range(52):
    x, y = R(-12, 12), R(-9.0, 10.0)
    if abs(x) < 7.8 and y < 3:
        continue
    stone(x, y, -0.13, R(0.21, 0.73), R(0.2, 0.8), R(0.28, 0.85), rng.choice(stones))
for j in range(9):
    x = R(9, 15)
    y = R(0, 9)
    stone(x, y, 0.28, 2.0, 1.8, 1.65, "383849")
    pine(x, y, 0.71, R(3.0, 9.0))
# Framing maple boughs with small individual crimson leaves
for side in [-1, 1]:
    bx = side * 7.55
    pole((bx, -6.4, -1), (bx * 0.94, -6.4, 8.2), 0.42, 0.16, "2a1d32", "Maples")
    for k in range(11):
        x = side * R(3.1, 7.4)
        y = R(-8.0, -5.0)
        z = R(6.4, 8.35) + (0.2 if side == 1 else 0)
        pole((bx, -6.5, 4.3), (x, y, z), 0.12, 0.027, "2a1d32", "Maples")
        for j in range(13):
            a, b, v = x + R(-0.76, 0.76), y + R(-0.6, 0.6), z + R(-0.42, 0.34)
            c = rng.choice(["e94516", "9f2240", "ff8120", "932338", "722540", "f15a1a"])
            stone(a, b, v, 0.42, 0.33, 0.29, c, "Wind_Maple", 6)
            for _ in range(14):
                xx, yy, zz = a + R(-0.56, 0.56), b + R(-0.5, 0.5), v + R(-0.4, 0.10)
                size = R(0.035, 0.119)
                geo(
                    [
                        (xx - size, yy, zz),
                        (xx + size * 0.27, yy - 0.06, zz - size * 0.89),
                        (xx + size, yy, zz + size * 0.22),
                        (xx, yy + 0.05, zz + size * 0.55),
                    ],
                    [(0, 1, 2), (0, 2, 3)],
                    c,
                    "Wind_Maple",
                )
for i in range(23):
    x, y = R(-7.3, 8.0), R(-6.8, 13.5)
    if 1 < x < 5 and y < 4:
        continue
    s = R(0.12, 0.27)
    box(x, y, 0.085, s * 1.5, s * 1.5, 0.10, dark, "Float_Offerings")
    box(x, y, 0.1 + s * 0.5, s, s, s, glow, "Float_Paper")
for group, (vertices, faces, colors) in groups.items():
    mesh = bpy.data.meshes.new(group)
    mesh.from_pydata(vertices, [], faces)
    indices = {}
    for poly, c in zip(mesh.polygons, colors):
        if c not in indices:
            indices[c] = len(indices)
            mesh.materials.append(paint(c))
        poly.material_index = indices[c]
    mesh.update()
    obj = bpy.data.objects.new(group, mesh)
    bpy.context.collection.objects.link(obj)
camera = bpy.data.cameras.new("Lake lens")
camera.lens = 29.5
cam = bpy.data.objects.new("Camera", camera)
cam.location = (0, -16, 3.85)
cam.rotation_euler = (Vector((0, 5, 3.27)) - cam.location).to_track_quat("-Z", "Y").to_euler()
bpy.context.collection.objects.link(cam)
bpy.context.scene.camera = cam
bpy.context.scene.render.resolution_x = 1920
bpy.context.scene.render.resolution_y = 1080
(root / "dist").mkdir(exist_ok=True)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=str(root / "dist/Lantern-Lake.blend"), compress=True)
bpy.ops.export_scene.gltf(
    filepath=str(root / "assets/models/lantern-lake.glb"),
    export_format="GLB",
    export_lights=True,
    export_cameras=True,
    export_animations=False,
    export_yup=True,
)
