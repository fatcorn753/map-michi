#!/usr/bin/env python3
"""data/raw の地図データから、アプリ用の SVG パスを data/maps.js に書き出す。

入力(data/raw/、出典は README の出典欄を参照):
  japan.topojson                 地球地図日本(国土地理院)を dataofjapan/land が変換したもの
  ne_50m_admin_0_countries.geojson  Natural Earth(パブリックドメイン)

実行: python3 -I tools/build_maps.py
"""
import json
import math
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
WIDTH = 1000.0      # viewBox の幅。高さは緯度経度の比から決める
MIN_STEP = 0.6      # 前の点からこの距離(viewBox 単位)未満の点は捨てる

# ---------- TopoJSON の復号(必要な部分だけ) ----------
def topo_rings(topo, geom):
    """geometry を [ポリゴン[リング[(lon,lat)]]] に直す。"""
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(idx):
        out = []
        for i in idx:
            a = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(a if not out else a[1:])
        return out

    if geom["type"] == "Polygon":
        return [[ring(r) for r in geom["arcs"]]]
    if geom["type"] == "MultiPolygon":
        return [[ring(r) for r in poly] for poly in geom["arcs"]]
    raise ValueError(geom["type"])


def geojson_polys(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    raise ValueError(geom["type"])


# ---------- 絞り込み・投影 ----------
def bbox(poly):
    xs = [p[0] for p in poly[0]]
    ys = [p[1] for p in poly[0]]
    return min(xs), max(xs), min(ys), max(ys)


def overlaps(b, box):
    return not (b[1] < box[0] or b[0] > box[1] or b[3] < box[2] or b[2] > box[3])


def keep_polys(polys, box, min_area=0.0):
    """範囲に重なるポリゴンだけ残す。ただし最大のものは(小国のため)面積に関係なく残す。"""
    scored = [(abs(bbox(p)[1] - bbox(p)[0]) * abs(bbox(p)[3] - bbox(p)[2]), p) for p in polys]
    scored = [s for s in scored if overlaps(bbox(s[1]), box)]
    if not scored:
        return []
    biggest = max(scored, key=lambda s: s[0])
    return [p for a, p in scored if a >= min_area or p is biggest[1]]


def make_projection(box):
    lon0, lon1, lat0, lat1 = box
    k = math.cos(math.radians((lat0 + lat1) / 2))  # 緯度の中央で横を縮める等距円筒図法
    scale = WIDTH / ((lon1 - lon0) * k)
    height = (lat1 - lat0) * scale

    def proj(lon, lat):
        return (lon - lon0) * k * scale, (lat1 - lat) * scale

    return proj, round(height, 1)


def shift_antimeridian(polys):
    """ロシアのチュクチ半島など、-180 側に分かれた部分を東へ連ねる。"""
    out = []
    for p in polys:
        if bbox(p)[1] < -100:
            p = [[(x + 360, y) for x, y in r] for r in p]
        out.append(p)
    return out


def to_path(polys, proj):
    parts = []
    for poly in polys:
        for ring in poly:
            last = None
            pts = []
            for lon, lat in ring:
                x, y = proj(lon, lat)
                if last and math.hypot(x - last[0], y - last[1]) < MIN_STEP:
                    continue
                pts.append((x, y))
                last = (x, y)
            if len(pts) < 3:
                continue
            parts.append("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + "Z")
    return "".join(parts)


def build_region(box, items, min_area=0.0, antimeridian=False):
    """items: [(id, name, polys)] → {w,h,shapes}"""
    proj, h = make_projection(box)
    shapes = []
    for sid, name, polys in items:
        polys = keep_polys(polys, box if not antimeridian else (-180, 180, box[2], box[3]), min_area)
        if antimeridian:
            polys = shift_antimeridian(polys)
            polys = keep_polys(polys, box, min_area)
        d = to_path(polys, proj)
        if d:
            shapes.append({"id": sid, "name": name, "d": d})
    return {"w": int(WIDTH), "h": h, "shapes": shapes}


def main() -> None:
    regions = json.loads((DATA / "regions.json").read_text(encoding="utf-8"))
    topo = json.loads((RAW / "japan.topojson").read_text(encoding="utf-8"))
    world = json.loads((RAW / "ne_50m_admin_0_countries.geojson").read_text(encoding="utf-8"))
    maps = {}
    for r in regions:
        items = []
        if r["source"] == "japan":
            ji = r["japan_ids"]  # {"8": "ibaraki", ...} か、JIS コードの配列(id は英語名から作る)
            ids = {int(k): v for k, v in ji.items()} if isinstance(ji, dict) else {int(k): None for k in ji}
            for g in next(iter(topo["objects"].values()))["geometries"]:
                pid = g["properties"]["id"]
                if pid in ids:
                    sid = ids[pid] or g["properties"]["nam"].split()[0].lower()
                    items.append((sid, g["properties"]["nam_ja"], topo_rings(topo, g)))
        else:
            for f in world["features"]:
                p = f["properties"]
                sid = p["ADM0_A3"].lower()
                if sid in r.get("exclude", []):
                    continue
                if sid in r.get("ids", []) or p["CONTINENT"] in r.get("continents", []):
                    items.append((sid, p.get("NAME_JA") or p["NAME"], geojson_polys(f["geometry"])))
        maps[r["id"]] = build_region(tuple(r["box"]), items, r.get("min_area", 0.0), r.get("antimeridian", False))

    out = "window.QUIZ_MAPS = " + json.dumps(maps, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (ROOT / "data" / "maps.js").write_text(out, encoding="utf-8")
    for k, v in maps.items():
        size = sum(len(s["d"]) for s in v["shapes"])
        print(f"{k}: {len(v['shapes'])} shapes, h={v['h']}, path {size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
