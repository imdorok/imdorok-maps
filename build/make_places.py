#!/usr/bin/env python3
"""OSM 원본(pbf)에서 지명 지도 places.pmtiles와 가까운 마을 목록 villages.tsv를 만든다.

사용법: python make_places.py <south-korea-261225.osm.pbf> <중간 파일 폴더> <결과 폴더>
중간 파일 폴더에는 같은 원본으로 build.py가 만든 권역 경계(<권역>.area.geojson)와 도로(<권역>.geojsonseq)가 있어야 한다.
places.pmtiles의 층은 둘이다. places는 지명, avoid는 글자가 피할 통행 제한 길(모양만)이다. 도로 팩에 글자나 기호 층을 붙이면
글꼴이나 그림을 못 받았을 때 그 타일의 도로와 통행 제한선까지 그려지지 않으므로 따로 둔다.
필요한 것: osmium-tool, tippecanoe, 파이썬 shapely·pyproj·pmtiles·mapbox-vector-tile
만든 뒤 타일을 다시 읽어 검사하고, 하나라도 어긋나면 결과를 남기지 않고 멈춘다.
"""
import collections
import glob
import gzip
import hashlib
import json
import math
import os
import re
import subprocess
import sys

import mapbox_vector_tile
from pmtiles.reader import MmapSource, all_tiles
from pyproj import Transformer
from shapely import STRtree, affinity, prepare
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from common import RESTRICTED

# OSM의 place=town에는 읍·면이 아닌 곳(삼천포, 웅상, 장유, 신도시 등)도 있다. 이름이 읍이나 면으로 끝나는 곳만 읍·면으로 본다.
TOWN = re.compile("[읍면]$")
# place=village로 적혀 있지만 길 이름인 곳
NOT_VILLAGES = {"초정로"}
# OSM에 잘못 적힌 이름. 같은 자료의 길 이름은 "화절령길"이다
FIXED_NAMES = {"회절령": "화절령"}
KIND = {"city": "si", "county": "si", "town": "eup", "village": "ri", "peak": "peak", "saddle": "sad"}
# 화면에 나타나는 배율(시·군 0, 읍·면 9, 나머지 11.5)에 맞춘 타일의 최소 배율
MIN_ZOOM = {"si": 0, "city": 0, "eup": 9, "ri": 11, "sad": 11, "peak": 11}
MAX_ZOOM = 13
NEAR_RESTRICTED = 300   # 통행 제한 길에서 이만큼(m) 안의 고개는 x=1. 앱이 제한 길 피하기에서 뺀다
AVOID_ZOOM = 6   # 앱의 최소 배율
MERGE_M = 1000
TWICE = ("하동군", "구례군", "해남군")   # 점이 두 개씩 있는 군. 고성군은 강원과 경남에 하나씩이라 둘 다 남긴다
# MapLibre 6은 이 글자만 기기 글꼴로 그린다. 하나라도 섞이면 그 타일의 지명이 모두 사라진다
DRAWABLE = re.compile("[가-힣０-９]+")
WIDE = {48 + i: 0xFF10 + i for i in range(10)}
METERS = Transformer.from_crs(4326, 5179, always_xy=True).transform


def run(*args):
    subprocess.run(args, check=True)


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def export(pbf, work, name, *filters):
    small, out = f"{work}/{name}.osm.pbf", f"{work}/{name}.jsonl"
    run("osmium", "tags-filter", pbf, *filters, "-o", small, "--overwrite", "--no-progress")
    run("osmium", "export", small, "-f", "geojsonseq", "-x", "print_record_separator=false", "--add-unique-id=type_id",
        "-o", out, "--overwrite", "--no-progress")
    with open(out, encoding="utf-8") as f:
        return [json.loads(row) for row in f]


def read_areas(work):
    areas = {}
    for path in sorted(glob.glob(f"{work}/*.area.geojson")):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        areas[os.path.basename(path).split(".")[0]] = unary_union(
            [shape(x["geometry"]) for x in d["features"]] if "features" in d else [shape(d.get("geometry", d))])
    assert len(areas) == 9, f"권역 경계가 9개가 아님: {sorted(areas)}"
    for a in areas.values():
        prepare(a)
    return areas


def region(areas, lon, lat):
    p = Point(lon, lat)
    for k, a in areas.items():
        if a.contains(p):
            return k
    # 권역 경계가 단순화돼 틈이 있다. 300 m까지는 가까운 권역으로 본다
    d, k = min((a.distance(p), k) for k, a in areas.items())
    return k if d < 0.003 else None


def read_places(rows, areas, dropped):
    result = []
    for x in rows:
        p = x["properties"]
        kind = KIND.get(p.get("place") or p.get("natural"))
        if not kind or x["geometry"]["type"] != "Point":
            continue
        raw = (p.get("name:ko") or p.get("name") or "").strip()
        lon, lat = x["geometry"]["coordinates"]
        name = re.sub(r"\(.*?\)", "", raw).replace(" ", "")
        name = FIXED_NAMES.get(name, name)
        where = region(areas, lon, lat)
        if not raw or not name:
            reason = "이름 없음"
        elif not where:
            reason = "남한 경계 밖"
        elif kind == "eup" and not TOWN.search(name):
            reason = "읍·면 아님"
        elif kind == "ri" and name in NOT_VILLAGES:
            reason = "길 이름"
        elif raw.endswith("삼각점"):
            reason = "삼각점"
        elif re.fullmatch(r"[0-9.]+", name):
            reason = "숫자뿐"
        elif re.fullmatch(r"[0-9.]+m?(봉|고지|봉우리)", name):
            reason = "숫자+봉·고지"
        elif not re.fullmatch("[가-힣]+" if kind in ("peak", "sad") else "[가-힣0-9]+", name):
            reason = "한글 외 글자"
        else:
            reason = None
        if reason:
            dropped[reason, kind].append(raw)
            continue
        try:
            height = round(float(re.sub("[^0-9.]", "", p.get("ele", "")) or 0))
        except ValueError:
            height = 0
        m = METERS(lon, lat)
        result.append({"id": int(x["id"][1:]), "k": kind, "n": name, "c": (lon, lat), "m": m, "osm": m, "e": height, "r": where})
    return result


def merge_twice(places):
    """점이 두 개인 군은 군청이 있는 읍에 가까운 점만 남긴다"""
    for name in TWICE:
        same = [a for a in places if a["k"] == "si" and a["n"] == name]
        town = next(a["m"] for a in places if a["k"] == "eup" and a["n"] == name[:-1] + "읍")
        for a in sorted(same, key=lambda a: distance(a["m"], town))[1:]:
            places.remove(a)


def move_to_offices(places, offices):
    """읍·면은 행정복지센터 자리로 옮긴다. 15 km 안에서 못 찾으면 OSM 점을 그대로 쓴다"""
    found = []
    for x in offices:
        name = x["properties"].get("name") or ""
        if re.search("사무소|주민센터|행정복지", name):
            c = shape(x["geometry"]).centroid
            found.append((name, (c.x, c.y), METERS(c.x, c.y)))
    missing = []
    for a in places:
        if a["k"] != "eup":
            continue
        near = [(distance(m, a["m"]), c, m) for name, c, m in found
                if re.search(r"(^|\s)" + a["n"], name) and distance(m, a["m"]) < 15000]
        if near:
            _, a["c"], a["m"] = min(near)
        else:
            missing.append(a["n"])
    return missing


def merge_near(places):
    """1 km 안의 같은 종류, 같은 이름은 하나만 남긴다. 높이가 적힌 것, 높은 것, OSM 번호가 작은 것 순으로 고른다"""
    kept, merged = collections.defaultdict(list), collections.Counter()
    for a in sorted(places, key=lambda a: (-a["e"], a["id"])):
        same = kept[a["k"], a["n"]]
        if a["k"] not in ("si", "city") and any(distance(a["m"], b["m"]) <= MERGE_M for b in same):
            merged[a["k"]] += 1
        else:
            same.append(a)
    return sorted((a for v in kept.values() for a in v), key=lambda a: a["id"]), merged


def inside_tile(lon, lat, low):
    """타일 끝에 걸친 점은 반올림 때문에 양쪽 타일 어디에서도 그려지지 않을 수 있다. 그 배율의 1.5칸만 안쪽으로 옮긴다"""
    x, y = lon / 360 + 0.5, 0.5 - math.asinh(math.tan(math.radians(lat))) / (2 * math.pi)
    for z in range(low, MAX_ZOOM + 1):
        def fix(v):
            n = v * 2 ** z * 4096
            r = n % 4096
            return v if 1 <= r <= 4095 else (n - r + (1.5 if r < 1 else 4094.5)) / 2 ** z / 4096
        x, y = fix(x), fix(y)
    return round((x - 0.5) * 360, 6), round(math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), 6)


def write_tiles(places, restricted, work, out):
    # 짧은 거리라 경도만 줄여서 잰다
    flat = lambda g: affinity.scale(shape(g), math.cos(math.radians(36)), 1, origin=(0, 0))
    lines = [flat(g) for g in restricted]
    tree = STRtree(lines)
    source = f"{work}/places.jsonl"
    with open(source, "w", encoding="utf-8") as f:
        # 앱은 타일에 적힌 차례로 자리를 준다. 높은 봉우리를 먼저 적는다(symbol-sort-key를 쓰면 봉우리마다 따로 그려 느리다)
        for a in sorted(places, key=lambda a: -(a["e"] or 0) if a["k"] == "peak" else 0):
            p = {"k": a["k"], "n": a["n"].translate(WIDE)}
            if a["k"] == "peak" and a["e"]:
                p["e"] = a["e"]
            if a["k"] == "sad":
                point = flat({"type": "Point", "coordinates": a["c"]})
                if lines[tree.nearest(point)].distance(point) * 111_320 < NEAR_RESTRICTED:
                    p["x"] = 1
            t = {"minzoom": MIN_ZOOM[a["k"]], "maxzoom": 10 if a["k"] == "si" else MAX_ZOOM}
            f.write(json.dumps({"type": "Feature", "tippecanoe": t, "properties": p,
                                "geometry": {"type": "Point", "coordinates": inside_tile(*a["c"], MIN_ZOOM[a["k"]])}}, ensure_ascii=False) + "\n")
    with open(f"{work}/avoid.jsonl", "w", encoding="utf-8") as f:
        for g in restricted:
            f.write(json.dumps({"type": "Feature", "tippecanoe": {"minzoom": AVOID_ZOOM}, "properties": {}, "geometry": g}) + "\n")
    # 메타데이터에 명령이 그대로 남으므로 상대 경로만 쓴다. 점을 솎지 않는다
    subprocess.run(["tippecanoe", "-q", "-f", "-P", "-o", "places.pmtiles", "-n", "임도록 지명", "-N", "임도록 지명",
                    "-A", "© OpenStreetMap contributors", "-Z0", f"-z{MAX_ZOOM}", "-r1", "-b0", "--preserve-input-order", "--no-feature-limit", "--no-tile-size-limit",
                    "-L", "places:places.jsonl", "-L", "avoid:avoid.jsonl"], cwd=work, check=True)
    os.replace(f"{work}/places.pmtiles", out)


def read_restricted(work):
    lines = []
    for path in sorted(glob.glob(f"{work}/*.geojsonseq")):
        with open(path, encoding="utf-8") as f:
            for row in f:
                if '"access"' in row:
                    x = json.loads(row)
                    # 짧은 길은 배율별로 늘인 사본이 있다. 원래 선은 하나뿐이다
                    if x["properties"].get("access") in RESTRICTED and x["tippecanoe"]["maxzoom"] >= MAX_ZOOM:
                        lines.append(x["geometry"])
    assert len(lines) > 100, "통행 제한 길을 읽지 못함"
    return lines


def write_villages(places, out):
    """위도<탭>경도<탭>이름. 앱이 그대로 읽어 모두 견준다"""
    rows = sorted((round(a["c"][1], 5), round(a["c"][0], 5), a["n"]) for a in places if a["k"] == "ri")
    with open(out, "w", encoding="utf-8") as f:
        f.writelines(f"{lat:.5f}\t{lon:.5f}\t{name}\n" for lat, lon, name in rows)


def check(places, tiles, villages):
    """결과 파일을 다시 읽어 견준다"""
    names = collections.Counter((a["k"], a["n"]) for a in places)
    assert names["si", "고성군"] + names["city", "고성군"] == 2, "고성군이 둘이 아님"
    twins = [n for (k, n), c in names.items() if k in ("si", "city") and c > 1 and n != "고성군"]
    assert not twins, f"이름이 같은 시·군: {twins}"
    seen = collections.defaultdict(collections.Counter)
    for (z, _, _), data in all_tiles(MmapSource(open(tiles, "rb"))):
        last = math.inf
        for f in mapbox_vector_tile.decode(gzip.decompress(data), default_options={"y_coord_down": True}).get("places", {"features": []})["features"]:
            p = f["properties"]
            assert DRAWABLE.fullmatch(p["n"]), f"기기 글꼴로 못 그리는 이름: {p['n']}"
            if p["k"] == "peak":
                assert p.get("e", 0) <= last, f"낮은 봉우리가 먼저 적힘: {p['n']}"
                last = p.get("e", 0)
            if not all(0 <= v < 4096 for v in f["geometry"]["coordinates"]):   # MapLibre는 타일 안의 점만 그린다
                continue
            seen[z][p["k"], p["n"]] += 1
    for z in range(MAX_ZOOM + 1):
        want = collections.Counter((a["k"], a["n"].translate(WIDE)) for a in places
                                   if MIN_ZOOM[a["k"]] <= z and not (a["k"] == "si" and z > 10))
        assert seen[z] == want, f"배율 {z}에서 지명이 다름: {list(((want - seen[z]) + (seen[z] - want)).items())[:5]}"
    with open(villages, encoding="utf-8") as f:
        assert sum(1 for _ in f) == sum(a["k"] == "ri" for a in places)


def main(pbf, work, out):
    dropped = collections.defaultdict(list)
    places = read_places(export(pbf, work, "names", "n/place=city,county,town,village", "n/natural=peak,saddle"),
                         read_areas(work), dropped)
    merge_twice(places)
    missing = move_to_offices(places, export(pbf, work, "offices", "nwr/amenity=townhall", "nwr/office=government"))
    towns = STRtree([Point(p) for a in places if a["k"] == "eup" for p in (a["m"], a["osm"])])
    for a in places:   # 1 km 안에 읍·면이 없는 시·군은 가까이 봐도 이름을 남긴다
        if a["k"] == "si" and not len(towns.query(Point(a["m"]), predicate="dwithin", distance=1000)):
            a["k"] = "city"
    places, merged = merge_near(places)

    tiles, villages = f"{work}/checked.pmtiles", f"{work}/villages.tsv"
    restricted = read_restricted(work)
    write_tiles(places, restricted, work, tiles)
    write_villages(places, villages)
    check(places, tiles, villages)
    print("피할 통행 제한 길", len(restricted))
    print("지명", len(places), dict(collections.Counter(a["k"] for a in places)))
    print("합침", dict(merged), "/ 행정복지센터를 못 찾은 읍·면", len(missing))
    for (reason, kind), v in sorted(dropped.items()):
        print("제외", reason, kind, len(v), v[:4])
    for made, name in ((tiles, "places.pmtiles"), (villages, "villages.tsv")):
        os.replace(made, f"{out}/{name}")
        with open(f"{out}/{name}", "rb") as f:
            data = f.read()
        print(name, len(data), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
