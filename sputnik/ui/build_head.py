"""Собрать облако точек головы Спутника: sputnik/ui/web/head.json.

Лицо — канонический меш MediaPipe (468 вершин, third_party/mediapipe_face). Затылок, уши и шея
достраиваются здесь же. Мимика — заранее посчитанные смещения точек («морфы»): окно смешивает их
с весами, губы и брови двигаются без скелета и без тяжёлой модели.

Запуск: uv run python -m sputnik.ui.build_head
"""

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
OBJ = ROOT / "third_party" / "mediapipe_face" / "canonical_face_model.obj"
OUT = Path(__file__).resolve().parent / "web" / "head.json"

rng = np.random.default_rng(7)

# --- индексы MediaPipe (x > 0 — левая сторона лица, справа для зрителя) ---
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
             152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
LIP_UPPER_OUT = [185, 40, 39, 37, 0, 267, 269, 270, 409]
LIP_LOWER_OUT = [146, 91, 181, 84, 17, 314, 405, 321, 375]
LIP_UPPER_IN = [191, 80, 81, 82, 13, 312, 311, 310, 415]
LIP_LOWER_IN = [95, 88, 178, 87, 14, 317, 402, 318, 324]
CORNERS_OUT = [61, 291]
CORNERS_IN = [78, 308]
LIPS = LIP_UPPER_OUT + LIP_LOWER_OUT + LIP_UPPER_IN + LIP_LOWER_IN + CORNERS_OUT + CORNERS_IN
# веки: пары «верхнее — нижнее» по вертикали; уголки глаз (33/133, 263/362) неподвижны
LIDS_R = [(246, 7), (161, 163), (160, 144), (159, 145), (158, 153), (157, 154), (173, 155)]
LIDS_L = [(466, 249), (388, 390), (387, 373), (386, 374), (385, 380), (384, 381), (398, 382)]
EYE_R = [33, 7, 163, 144, 145, 153, 154, 155, 133, 246, 161, 160, 159, 158, 157, 173]
EYE_L = [263, 249, 390, 373, 374, 380, 381, 382, 362, 466, 388, 387, 386, 385, 384, 398]
BROW_R = [46, 53, 52, 65, 55, 70, 63, 105, 66, 107]
BROW_L = [276, 283, 282, 295, 285, 300, 293, 334, 296, 336]
BROW_INNER = [55, 65, 107, 66, 285, 295, 336, 296]


def load_obj():
    verts, faces = [], []
    for line in OBJ.read_text().splitlines():
        if line.startswith("v "):
            verts.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("f "):
            faces.append([int(p.split("/")[0]) - 1 for p in line.split()[1:4]])
    return np.array(verts), np.array(faces)


def neighbours(n, faces):
    adj = [set() for _ in range(n)]
    for a, b, c in faces:
        adj[a] |= {b, c}
        adj[b] |= {a, c}
        adj[c] |= {a, b}
    return [sorted(s) for s in adj]


def diffuse(adj, fixed: dict[int, np.ndarray], zero: set[int], dim=3, iters=400):
    """Гармоническое продолжение: в fixed значения заданы, в zero — ноль, остальное сглаживается."""
    n = len(adj)
    val = np.zeros((n, dim))
    for i, v in fixed.items():
        val[i] = v
    free = [i for i in range(n) if i not in fixed and i not in zero]
    for _ in range(iters):
        new = val.copy()
        for i in free:
            new[i] = val[adj[i]].mean(axis=0)
        val = new
    return val


def far_from(verts, center, radius):
    return {i for i, p in enumerate(verts) if np.linalg.norm(p - center) > radius}


def build_face_morphs(v, adj):
    morphs = {}
    mouth = v[[13, 14]].mean(axis=0)

    # Челюсть: вес 1 у нижней губы и подбородка, 0 у верхней губы и всего выше; поворот + сдвиг вперёд.
    fixed = {i: np.array([1.0]) for i in LIP_LOWER_OUT + LIP_LOWER_IN + [152, 148, 377, 176, 400, 149, 378]}
    fixed |= {i: np.array([0.0]) for i in LIP_UPPER_OUT + LIP_UPPER_IN}
    fixed |= {i: np.array([0.5]) for i in CORNERS_OUT + CORNERS_IN}
    zero = {i for i, p in enumerate(v) if p[1] > -2.6} | {i for i in FACE_OVAL if v[i][1] > -2.0}
    w = diffuse(adj, fixed, zero - set(fixed), dim=1)[:, 0]
    theta, pivot = 0.2, np.array([0.0, 0.8, -4.5])
    c, s = np.cos(theta), np.sin(theta)
    rel = v - pivot
    rot = np.stack([rel[:, 0], rel[:, 1] * c - rel[:, 2] * s, rel[:, 1] * s + rel[:, 2] * c], axis=1)
    morphs["jawOpen"] = (rot - rel + np.array([0.0, -0.35, 1.0])) * w[:, None]
    jaw_weight = w

    def lips_field(fn, radius=3.6):
        fixed = {i: fn(i) for i in LIPS}
        return diffuse(adj, fixed, far_from(v, mouth, radius) - set(fixed))

    # «о/у»: губы собираются к центру и вытягиваются вперёд
    def round_(i):
        x = v[i][0] - mouth[0]
        return np.array([-0.38 * x, 0.0, 0.55 * (1 - min(abs(x) / 2.5, 1) * 0.6)])
    morphs["mouthRound"] = lips_field(round_)

    # «и/э»: губы растягиваются в стороны, немного приоткрывая зубы
    def wide(i):
        x = v[i][0] - mouth[0]
        dy = 0.08 if i in LIP_UPPER_IN else -0.12 if i in LIP_LOWER_IN else 0.0
        return np.array([0.16 * x, dy, -0.12 * min(abs(x) / 2.5, 1)])
    morphs["mouthWide"] = lips_field(wide)

    # Улыбка и грусть — по уголкам рта, отдельно для каждой стороны
    for side, sign, corner in (("L", 1, 291), ("R", -1, 61)):
        def smile(i, sign=sign, corner=corner):
            x = v[i][0]
            if x * sign < -0.3:
                return np.zeros(3)
            k = np.clip(x * sign / abs(v[corner][0]), 0, 1) ** 1.5
            return np.array([0.55 * sign, 0.95, -0.3]) * k
        fixed = {i: smile(i) for i in LIPS}
        cheek = v[corner] + np.array([1.2 * sign, 1.6, 0.0])
        cheek_ids = [i for i, p in enumerate(v) if np.linalg.norm(p - cheek) < 1.0]
        fixed |= {i: np.array([0.15 * sign, 0.45, 0.1]) for i in cheek_ids}
        morphs[f"smile{side}"] = diffuse(adj, fixed, far_from(v, v[corner], 4.2) - set(fixed))

    def frown(i):
        x = v[i][0] - mouth[0]
        k = min(abs(x) / 2.45, 1) ** 1.5
        return np.array([-0.1 * np.sign(x), -0.8, 0.0]) * k
    morphs["frown"] = lips_field(frown)

    # Брови
    eyes = set(EYE_L + EYE_R)
    for side, brow, sign in (("L", BROW_L, 1), ("R", BROW_R, -1)):
        center = v[brow].mean(axis=0)
        zero = (far_from(v, center, 4.0) | eyes) - set(brow)
        morphs[f"browUp{side}"] = diffuse(adj, {i: np.array([0, 1.15, 0.1]) for i in brow}, zero)
        down = {i: np.array([-0.35 * sign if i in BROW_INNER else 0.0, -0.7 if i in BROW_INNER else -0.35, 0.1]) for i in brow}
        morphs[f"browDown{side}"] = diffuse(adj, down, zero)
    zero = (far_from(v, v[BROW_INNER].mean(axis=0), 4.0) | eyes) - set(BROW_L + BROW_R)
    inner = {i: np.array([0, 1.0 if i in BROW_INNER else 0.0, 0]) for i in BROW_L + BROW_R}
    morphs["browInnerUp"] = diffuse(adj, inner, zero)

    # Веки: верхнее опускается до нижнего; прищур — нижнее чуть вверх
    for side, lids, ring in (("L", LIDS_L, EYE_L), ("R", LIDS_R, EYE_R)):
        center = v[ring].mean(axis=0)
        brow = BROW_L if side == "L" else BROW_R
        lower = [lo for _, lo in lids] + [ring[0], ring[8]]
        zero = (far_from(v, center, 3.2) | set(brow)) - {up for up, _ in lids}
        fixed = {up: np.array([0, (v[lo][1] - v[up][1]) * 0.95, 0.05]) for up, lo in lids}
        fixed |= {i: np.zeros(3) for i in lower}
        morphs[f"blink{side}"] = diffuse(adj, fixed, zero - set(fixed))
        fixed = {lo: np.array([0, 0.28, 0.03]) for _, lo in lids}
        fixed |= {up: np.array([0, -0.12, 0]) for up, _ in lids}
        morphs[f"squint{side}"] = diffuse(adj, fixed, zero - set(fixed))
        fixed = {up: np.array([0, 0.35, 0]) for up, _ in lids} | {i: np.zeros(3) for i in lower}
        morphs[f"eyeWide{side}"] = diffuse(adj, fixed, zero - set(fixed))
    return morphs, jaw_weight


def ellipsoid_radius(d):
    a = 8.0
    b = 11.6 if d[1] > 0 else 10.5
    c = 9.8 if d[2] < 0 else 9.0
    return 1 / np.sqrt((d[0] / a) ** 2 + (d[1] / b) ** 2 + (d[2] / c) ** 2)


def inside(poly, pt):
    x, y = pt
    res = False
    for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, axis=0)):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            res = not res
    return res


def angles(d):
    return np.array([np.arctan2(d[0], d[2]), np.arcsin(np.clip(d[1], -1, 1))])


def build_shell(v, center, count=1500):
    oval = v[FACE_OVAL]
    oval_dirs = [(p - center) / np.linalg.norm(p - center) for p in oval]
    oval_r = [np.linalg.norm(p - center) for p in oval]
    poly = np.array([angles(d) for d in oval_dirs])
    pts = []
    golden = np.pi * (3 - np.sqrt(5))
    for k in range(count):
        y = 1 - 2 * (k + 0.5) / count
        r = np.sqrt(1 - y * y)
        d = np.array([np.cos(golden * k) * r, y, np.sin(golden * k) * r])
        d = d + rng.normal(0, 0.012, 3)
        d /= np.linalg.norm(d)
        a = angles(d)
        if inside(poly, a):
            continue
        dist = np.linalg.norm(poly - a, axis=1)
        if dist.min() < 0.06:
            continue
        # у края лица радиус плавно подстраивается под контур лица
        wts = np.exp(-(dist / 0.18) ** 2)
        f = min(wts.sum(), 1.0)
        r_face = (wts @ oval_r) / max(wts.sum(), 1e-9)
        radius = (1 - f) * ellipsoid_radius(d) + f * r_face
        p = center + d * radius
        if p[1] < -5.0 and p[2] < 2.5:  # низ черепа уходит в шею
            continue
        if p[1] < -3.0 and p[2] > 0.0:  # под лицом — челюсть и шея строятся отдельно
            continue
        pts.append(p)
    return np.array(pts)


def build_ears():
    pts = []
    for sign in (1, -1):
        for _ in range(150):
            t = rng.uniform(-0.3, 1.75) * np.pi  # открытый к лицу «C»
            s = np.sqrt(rng.uniform(0.15, 1.0))
            y = 0.4 + 3.0 * s * np.cos(t)
            z = -4.6 - 1.7 * s * np.sin(t)
            x = sign * (7.3 + 1.1 * s ** 2 + rng.normal(0, 0.1))
            pts.append([x, y, z])
    return np.array(pts)


def build_neck():
    pts = []
    for _ in range(420):
        a = rng.uniform(0, 2 * np.pi)
        front = (np.cos(a) + 1) / 2  # 1 — спереди, 0 — сзади
        top = -5.4 - 4.6 * front
        y = rng.uniform(-19.0, top)
        grow = 1 + 0.25 * np.clip((-14 - y) / 5, 0, 1) ** 2
        x = 5.0 * np.sin(a) * grow
        z = -2.4 + 5.0 * np.cos(a) * grow ** 0.5
        pts.append([x, y, z])
    return np.array(pts)


def knn_edges(pts, offset, k=3, max_len=2.2):
    edges = set()
    d = np.linalg.norm(pts[:, None] - pts[None], axis=2)
    np.fill_diagonal(d, np.inf)
    for i in range(len(pts)):
        for j in np.argsort(d[i])[:k]:
            if d[i, j] < max_len:
                edges.add((offset + min(i, j), offset + max(i, j)))
    return edges


def main():
    v, faces = load_obj()
    adj = neighbours(len(v), faces)
    face_morphs, _ = build_face_morphs(v, adj)

    # Дополнительные точки на треугольниках лица: плотнее «пыль», двигаются вместе с мимикой.
    extra_tri = rng.choice(len(faces), 1100)
    bary = rng.dirichlet([1.2, 1.2, 1.2], len(extra_tri))
    extra = np.einsum("nk,nkd->nd", bary, v[faces[extra_tri]])

    center = np.array([0.0, 1.6, -3.2])
    shell, ears, neck = build_shell(v, center), build_ears(), build_neck()

    groups = [("face", v), ("dust", extra), ("shell", shell), ("ear", ears), ("neck", neck)]
    pos = np.concatenate([g for _, g in groups])
    kinds, offsets, off = [], {}, 0
    for k, (name, g) in enumerate(groups):
        offsets[name] = off
        kinds += [k] * len(g)
        off += len(g)
    n = len(pos)

    morphs = {}
    for name, delta in face_morphs.items():
        full = np.zeros((n, 3))
        full[: len(v)] = delta
        full[offsets["dust"]: offsets["dust"] + len(extra)] = np.einsum("nk,nkd->nd", bary, delta[faces[extra_tri]])
        morphs[name] = full
    # Шея и затылок у челюсти тянутся за подбородком, затухая с расстоянием.
    for name in ("shell", "neck"):
        g, o = dict(groups)[name], offsets[name]
        for i, p in enumerate(g):
            dist = np.linalg.norm(v - p, axis=1)
            j = int(np.argmin(dist))
            morphs["jawOpen"][o + i] = face_morphs["jawOpen"][j] * np.exp(-(dist[j] / 2.5) ** 2)

    # Рёбра: сетка лица целиком; пыль — к вершинам своего треугольника; остальное — ближайшие соседи.
    edges = set()
    upper, lower = set(LIP_UPPER_IN), set(LIP_LOWER_IN)
    for a, b, c in faces:
        if {a, b, c} <= upper | lower | set(CORNERS_IN):  # треугольники, закрывающие рот изнутри
            continue
        for i, j in ((a, b), (b, c), (a, c)):
            if (i in upper and j in lower) or (i in lower and j in upper):
                continue
            edges.add((min(i, j), max(i, j)))
    dust_edges = set()
    for k, tri in enumerate(extra_tri):
        for j in rng.choice(faces[tri], rng.integers(1, 3), replace=False):
            dust_edges.add((int(j), offsets["dust"] + k))
    other = np.concatenate([shell, ears, neck])
    edges |= knn_edges(other, offsets["shell"], k=3, max_len=2.4)
    # шов между затылком и контуром лица
    for i in FACE_OVAL:
        dist = np.linalg.norm(other - v[i], axis=1)
        for j in np.argsort(dist)[:2]:
            if dist[j] < 3.0:
                edges.add((i, offsets["shell"] + int(j)))

    # Черты лица — яркие линии поверх сетки, чтобы мимика читалась издалека.
    def chain(ids, closed=False):
        pairs = list(zip(ids, ids[1:])) + ([(ids[-1], ids[0])] if closed else [])
        return [int(x) for p in pairs for x in p]
    features = []
    for brow in ([46, 53, 52, 65, 55], [70, 63, 105, 66, 107], [276, 283, 282, 295, 285], [300, 293, 334, 296, 336]):
        features += chain(brow)
    features += chain([61] + LIP_UPPER_OUT + [291] + LIP_LOWER_OUT[::-1], closed=True)
    features += chain([78] + LIP_UPPER_IN + [308] + LIP_LOWER_IN[::-1], closed=True)
    features += chain([33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7], closed=True)
    features += chain([263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249], closed=True)
    features += chain([168, 6, 197, 195, 5, 4])  # спинка носа

    # Яркость точки: узлы лица ярче, шея гаснет книзу.
    bright = np.ones(n)
    bright[offsets["dust"]: offsets["shell"]] = 0.8
    bright[offsets["shell"]: offsets["ear"]] = 0.85
    neck_y = neck[:, 1]
    bright[offsets["neck"]:] = 0.75 * np.clip((neck_y + 19) / 9, 0, 1) ** 1.5
    for i in LIPS + EYE_L + EYE_R + BROW_L + BROW_R:
        bright[i] = 1.25

    q = lambda a: np.round(np.asarray(a, dtype=float).ravel(), 3).tolist()
    data = {
        "count": n,
        "positions": q(pos),
        "kinds": kinds,
        "brightness": q(bright),
        "edges": [int(x) for e in sorted(edges) for x in e],
        "dustEdges": [int(x) for e in sorted(dust_edges) for x in e],
        "features": features,
        "morphs": {k: q(m) for k, m in morphs.items()},
        "eyes": {"L": q(v[EYE_L].mean(axis=0)), "R": q(v[EYE_R].mean(axis=0))},
        "mouth": q(v[[13, 14]].mean(axis=0)),
    }
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    print(f"{OUT}: {n} точек, {len(edges) + len(dust_edges)} рёбер, {len(morphs)} морфов, "
          f"{OUT.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    main()
