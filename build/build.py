#!/usr/bin/env python3
"""OSM 원본(pbf)에서 권역별 도로 지도 팩(PMTiles)과 manifest.json을 만든다. 규격은 README.md

사용법: python build.py <south-korea-261225.osm.pbf> <중간 파일 폴더> [권역 id ...]
권역을 적으면 그것만 만들고, 나머지는 out/의 파일과 manifest.json에 있는 값을 그대로 둔다.
필요한 것: osmium-tool, tippecanoe, 파이썬 shapely·pyproj
"""
import hashlib
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import shapely
from shapely.geometry import mapping, shape
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from common import (EXTENT, HIGHWAYS, KEEP_ZOOM, KEYS, MAX_ZOOM, MIN_ZOOM, OUT, RESTRICTED, VEHICLE_KEYS, car_access,
                    config, degrees, is_critical, meters)

# 권역 경계를 이만큼 안으로 줄인 뒤 단순화한다. 단순화 오차가 더 작아 실제 경계를 넘지 않는다.
OUTLINE_INSET_M = 300


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def digest(path, name):
    h = hashlib.new(name)
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def polygons(g):
    return list(getattr(g, "geoms", [g]))


def min_zoom(p):
    """축소했을 때 덜 중요한 길을 뺀다. 출입 제한 도로는 어느 줌에서도 일부러 빼지 않는다."""
    if p["highway"] in ("motorway", "trunk", "primary", "secondary") or p.get("access") in RESTRICTED:
        return MIN_ZOOM
    return 8


def read_provinces(pbf, work):
    small, out = f"{work}/admin4.osm.pbf", f"{work}/admin4.geojson"
    run("osmium", "tags-filter", pbf, "r/admin_level=4", "-o", small, "--overwrite", "--no-progress")
    run("osmium", "export", small, "--geometry-types=polygon", "-f", "geojson", "-o", out, "--overwrite", "--no-progress")
    with open(out, encoding="utf-8") as f:
        return {x["properties"]["name"]: shape(x["geometry"]) for x in json.load(f)["features"]
                if x["properties"].get("admin_level") == "4"}


def read_roads(pbf, work):
    small, out, cfg = f"{work}/roads.osm.pbf", f"{work}/roads.geojsonseq", f"{work}/export.json"
    run("osmium", "tags-filter", pbf, "w/highway=" + ",".join(HIGHWAYS), "-o", small, "--overwrite", "--no-progress")
    with open(cfg, "w") as f:   # 닫힌 길도 선으로 내보낸다. area=yes인 길은 osmium이 면으로만 내보낸다.
        json.dump({"linear_tags": True, "area_tags": ["area=yes"], "include_tags": sorted({*KEYS, *VEHICLE_KEYS})}, f)
    run("osmium", "export", small, "-c", cfg, "--geometry-types=linestring,polygon", "-f", "geojsonseq", "--add-unique-id=type_id",
        "-x", "print_record_separator=false", "-o", out, "--overwrite", "--no-progress")
    roads, lines = [], []
    with open(out, encoding="utf-8") as f:
        for row in f:
            x = json.loads(row)
            kind, number = x["id"][0], int(x["id"][1:])
            x["id"] = number
            if kind == "a":   # 면의 번호는 way 번호의 두 배다. 바깥 테두리를 선으로 쓴다.
                x["id"] = number // 2
                x["geometry"] = {"type": "LineString", "coordinates": x["geometry"]["coordinates"][0][0]}
            access = car_access(x["properties"])
            x["properties"] = {k: v for k, v in x["properties"].items() if k in KEYS and k != "access"}
            if access:
                x["properties"]["access"] = access
            roads.append(x)
            lines.append(x["geometry"]["coordinates"])
    counts = [len(c) for c in lines]
    index = [i for i, n in enumerate(counts) for _ in range(n)]
    lines = shapely.linestrings([p for c in lines for p in c], indices=index)
    return roads, lines


def widen(line, zoom):
    """이 줌의 타일 좌표로 반올림하면 점이 되어 사라질 만큼 짧은 길을, 겨우 남는 길이(1.5칸, 화면에서 0.2pt)로 늘인 선.
    충분히 긴 길이면 None."""
    west, south, east, north = line.bounds
    dx = 360 / 2 ** zoom / EXTENT
    dy = dx * math.cos(math.radians(south))
    if max((east - west) / dx, (north - south) / dy) >= 1.5:
        return None
    x, y = (west + east) / 2, (south + north) / 2
    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
    a, b = (x1 - x0) / dx, (y1 - y0) / dy
    k = max(abs(a), abs(b))
    a, b = (0.75 * a / k * dx, 0.75 * b / k * dy) if k else (0.75 * dx, 0)
    return shapely.LineString([(x - a, y - b), (x + a, y + b)])


def variants(line, p):
    """(선, 최소 줌, 최대 줌). 짧은 길은 빠지면 안 되는 줌에서만 늘인 선을 쓰고 나머지 줌은 원래 모양이다."""
    low, first = min_zoom(p), KEEP_ZOOM if is_critical(p) else MAX_ZOOM
    result, z = [], first
    while z <= MAX_ZOOM and (wide := widen(line, z)) is not None:
        result.append((wide, z, z))
        z += 1
    if not result:
        return [(line, low, MAX_ZOOM)]
    if z <= MAX_ZOOM:
        result.append((line, z, MAX_ZOOM))
    return [(line, low, first - 1)] + result


def outline(area):
    """앱이 현재 위치의 권역을 판정하고 겹치는 강원 도로를 빼는 데 쓰는 다각형. 권역 밖으로 나가지 않는다."""
    small = meters(area).buffer(-OUTLINE_INSET_M).simplify(OUTLINE_INSET_M * 0.9)
    rings = []
    for p in polygons(degrees(small)):
        assert not p.interiors, "권역 경계에 구멍이 있음"
        rings.append([[round(x, 5), round(y, 5)] for x, y in orient(p).exterior.coords])
    made = unary_union([shapely.Polygon(r) for r in rings])
    assert made.is_valid and area.contains(made), "단순화한 경계가 실제 경계를 벗어남"
    return rings


def cut(line, area):
    """권역 안에 있는 부분들"""
    return [g for g in polygons(line.intersection(area)) if g.geom_type == "LineString" and g.length > 0]


def build(region, area, roads, lines, tree, work):
    touching = set(tree.query(area, predicate="intersects"))
    whole = set(tree.query(area, predicate="contains"))
    source, count = f"{work}/{region['id']}.geojsonseq", 0
    with open(source, "w", encoding="utf-8") as f:
        for i in sorted(touching):
            parts = [lines[i]] if i in whole else cut(lines[i], area)
            count += bool(parts)
            for part in parts:
                for line, low, high in variants(part, roads[i]["properties"]):
                    f.write(json.dumps({"type": "Feature", "id": roads[i]["id"], "tippecanoe": {"minzoom": low, "maxzoom": high},
                                        "properties": roads[i]["properties"], "geometry": mapping(line)},
                                       ensure_ascii=False, separators=(",", ":")) + "\n")
    name = file_name(region)
    # 메타데이터에 명령이 그대로 남으므로 상대 경로만 쓴다
    run("tippecanoe", "-q", "-f", "-P", "-o", name, "-l", "roads", "-n", f"임도록 {region['name']}",
        "-A", "© OpenStreetMap contributors, ODbL", f"-Z{MIN_ZOOM}", f"-z{MAX_ZOOM}",
        "-r1", "--no-feature-limit", "--no-tile-size-limit",   # 도로를 솎아내지 않는다
        "--simplify-only-low-zooms",                            # 최대 줌은 모양도 그대로
        "-T", "highway:string", "-T", "name:string", "-T", "surface:string", "-T", "tracktype:string", "-T", "access:string",
        os.path.basename(source), cwd=work)
    return count


def file_name(region):
    return f"{region['id']}-{region['version']}.pmtiles"


def publish(regions, work):
    """새로 만든 팩을 out/으로 옮긴다. 이미 있는 파일은 바꾸지 않는다.
    같은 이름으로 내용이 바뀌면, 받아 둔 앱은 업데이트를 모르고 옛 목록을 가진 앱은 "손상"으로 끝난다."""
    names = [file_name(r) for r in regions]
    changed = [n for n in names if os.path.exists(f"{OUT}/{n}") and digest(f"{OUT}/{n}", "sha256") != digest(f"{work}/{n}", "sha256")]
    if changed:
        sys.exit(f"멈춤: 같은 버전 번호인데 내용이 다름 {changed}. regions.json에서 그 권역의 version을 올릴 것. out/은 바꾸지 않았음")
    for n in names:
        if not os.path.exists(f"{OUT}/{n}"):
            os.replace(f"{work}/{n}", f"{OUT}/{n}")


def check_versions(regions):
    """만들 권역의 버전이 이미 만든 것보다 낮으면 멈춘다. 앱은 버전이 올라가야 업데이트로 안다."""
    if not os.path.exists(f"{OUT}/manifest.json"):
        return
    with open(f"{OUT}/manifest.json", encoding="utf-8") as f:
        old = {r["id"]: r["version"] for r in json.load(f)["regions"]}
    for r in regions:
        if r["version"] < old.get(r["id"], 0):
            sys.exit(f"멈춤: {r['id']}의 version이 {old[r['id']]}에서 {r['version']}(으)로 낮아짐. regions.json을 고칠 것")


def kept(regions):
    """이번에 만들지 않는 권역의 manifest 항목. 파일과 버전이 그대로인지 확인한다."""
    if not regions:
        return {}
    with open(f"{OUT}/manifest.json", encoding="utf-8") as f:
        old = {r["id"]: r for r in json.load(f)["regions"]}
    for r in regions:
        o = old.get(r["id"])
        if not o or o["version"] != r["version"]:
            sys.exit(f"멈춤: {r['id']}의 version이 out/manifest.json과 다름. 이 권역도 함께 만들 것")
        if digest(f"{OUT}/{o['url']}", "sha256") != o["sha256"]:
            sys.exit(f"멈춤: out/{o['url']}이 manifest.json과 다름")
    return {r["id"]: old[r["id"]] for r in regions}


def main(pbf, work, *only):
    os.makedirs(work, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    work = os.path.abspath(work)
    with open(pbf + ".md5") as f:
        assert f.read().split()[0] == digest(pbf, "md5"), "원본의 md5가 다름"
    stamp = json.loads(run("osmium", "fileinfo", "-j", pbf, capture_output=True).stdout)["header"]["option"]["timestamp"]

    cfg = config()
    if unknown := set(only) - {r["id"] for r in cfg["regions"]}:
        sys.exit(f"멈춤: 없는 권역 {sorted(unknown)}")
    making = [r for r in cfg["regions"] if not only or r["id"] in only]
    check_versions(making)
    entries = kept([r for r in cfg["regions"] if r not in making])
    provinces = read_provinces(pbf, work)
    used = [n for r in cfg["regions"] for n in r["admin"]]
    assert sorted(used) == sorted(provinces), f"시·도가 바뀜. regions.json을 고칠 것: {set(used) ^ set(provinces)}"
    roads, lines = read_roads(pbf, work)
    print(f"원본 {stamp}, 도로 {len(roads):,}개")
    tree = shapely.STRtree(lines)

    # 앱이 이웃 팩과 겹쳐 그리지 않도록 실제 시·도 경계에서 자른다. 시·도 밖(북한 쪽) 도로는 어느 팩에도 없다.
    areas = {r["id"]: unary_union([provinces[n] for n in r["admin"]]) for r in cfg["regions"]}
    for rid, area in areas.items():
        shapely.prepare(area)
        with open(f"{work}/{rid}.area.geojson", "w") as f:
            json.dump(mapping(area), f)

    with ThreadPoolExecutor(3) as pool:
        counts = list(pool.map(lambda r: build(r, areas[r["id"]], roads, lines, tree, work), making))
    publish(making, work)

    for r, count in zip(making, counts):
        file = file_name(r)
        path = f"{OUT}/{file}"
        with open(path, "rb") as f:   # PMTiles v3 머리말의 범위 (경도·위도 × 10^7)
            head = f.read(127)
        west, south, east, north = (int.from_bytes(head[i:i + 4], "little", signed=True) / 1e7 for i in (102, 106, 110, 114))
        rings = outline(areas[r["id"]])
        xs, ys = [p[0] for g in rings for p in g], [p[1] for g in rings for p in g]
        # 앱은 bounds를 먼저 보고 outline을 보므로, bounds는 도로가 없는 바다까지 담는다
        entries[r["id"]] = {
            "id": r["id"], "name": r["name"], **({"areas": r["areas"]} if "areas" in r else {}),
            "version": r["version"], "date": stamp[:10],
            "bounds": {"west": min(west, *xs), "south": min(south, *ys), "east": max(east, *xs), "north": max(north, *ys)},
            "outline": rings, "bytes": os.path.getsize(path), "sha256": digest(path, "sha256"), "url": file}
        print(f"{r['id']:10} 도로 {count:>7,}개  {entries[r['id']]['bytes'] / 1e6:6.1f} MB  경계 {len(rings)}개 {len(xs)}점")
    manifest = {"format": 1, "attribution": "© OpenStreetMap contributors", "license": "ODbL-1.0", "sourceTimestamp": stamp,
                "regions": [entries[r["id"]] for r in cfg["regions"]]}
    with open(f"{work}/manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(f"{work}/manifest.json", f"{OUT}/manifest.json")


if __name__ == "__main__":
    main(*sys.argv[1:])
