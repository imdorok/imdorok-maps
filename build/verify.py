#!/usr/bin/env python3
"""out/의 팩과 manifest.json을 원본 pbf와 비교한다. 하나라도 어긋나면 실패로 끝난다.

사용법: python verify.py <south-korea-261225.osm.pbf> <build.py가 쓴 중간 파일 폴더> [권역 id ...]
권역을 적으면 그 팩만 원본과 비교한다. manifest.json은 항상 전부 검사한다.
build.py와 달리 원본은 osmium-tool이 아닌 pyosmium으로 다시 읽는다.
필요한 것: 파이썬 osmium, shapely, pyproj, pmtiles, mapbox-vector-tile
"""
import collections
import gzip
import hashlib
import json
import math
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import mapbox_vector_tile
import numpy as np
import osmium
import shapely
from pmtiles.reader import MmapSource, Reader, all_tiles
from shapely.geometry import shape

from common import EXTENT, HIGHWAYS, KEEP_ZOOM, KEYS, MAX_ZOOM, MIN_ZOOM, OUT, config

WORLD = EXTENT << MAX_ZOOM
# 제한 규칙은 build.py의 것을 가져오지 않고 여기서 따로 계산한다
RED = {"no", "private", "permit", "forestry", "agricultural", "military", "official"}
# 이름, 위도, 경도, 권역
PLACES = [("인천(부평)", 37.456, 126.705, "capital"), ("백령도", 37.967, 124.715, "capital"),
          ("연평도", 37.667, 125.700, "capital"), ("울릉도", 37.484, 130.905, "gyeongbuk"),
          ("군위", 36.243, 128.573, "gyeongbuk"), ("제주시", 33.500, 126.531, "jeju"),
          ("추자도", 33.9526, 126.3040, "jeju"), ("가파도", 33.1676, 126.2720, "jeju"),
          ("흑산도", 34.684, 125.435, "jeonnam"), ("거제도", 34.880, 128.621, "gyeongnam"),
          ("안면도", 36.510, 126.340, "chungnam"), ("평창 대화", 37.500, 128.455, "gangwon"),
          ("청주", 36.642, 127.489, "chungbuk"), ("전주", 35.824, 127.148, "jeonbuk")]


def mercator(lonlat):
    lon, lat = lonlat[:, 0], np.radians(lonlat[:, 1])
    return np.column_stack([(lon / 360 + 0.5) * WORLD,
                            (0.5 - np.log(np.tan(np.pi / 4 + lat / 2)) / (2 * np.pi)) * WORLD])


def expected_access(way):
    """승용차가 제한되는지와 팩에 있어야 할 access 값"""
    car, motor, any_vehicle, access = (way.tags.get(k) for k in ("motorcar", "motor_vehicle", "vehicle", "access"))
    if car is not None:
        rule = car
    elif motor is not None:
        rule = motor
    elif any_vehicle is not None:
        rule = any_vehicle
    else:
        rule = access
    if rule in RED:
        return rule
    return access


def must_keep(p):
    return p["highway"] == "track" or p.get("access") in RED


def read_source(pbf):
    ids, props, lines, changed = [], [], [], collections.Counter()
    for w in osmium.FileProcessor(pbf).with_locations().with_filter(osmium.filter.KeyFilter("highway")):
        if not w.is_way() or w.tags.get("highway") not in HIGHWAYS:
            continue
        points = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
        if len(set(points)) < 2:
            print("선이 되지 않는 way(점이 하나뿐):", w.id, len(w.nodes))
            continue
        ids.append(w.id)
        p = {k: w.tags[k] for k in KEYS if k in w.tags}
        access = expected_access(w)
        if p.get("access") in RED:
            assert access in RED, f"빨갛던 도로가 빠짐: {w.id}"
        if access != p.get("access"):
            changed["새로 빨간 도로" if p.get("access") not in RED else "이미 빨갛지만 값이 바뀐 도로", p.get("access"), access] += 1
            p["access"] = access
        props.append(p)
        lines.append(shapely.linestrings(points))
    print("access를 바꾼 도로 (원래 값, 팩의 값)", dict(changed))
    return ids, props, lines


def tile_of(lat, lon, z):
    return (int((lon / 360 + 0.5) * 2 ** z),
            int((0.5 - math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) / (2 * math.pi)) * 2 ** z))


def check(args):
    region, source = args
    errors = []
    rid = region["id"]
    with open(f"{OUT}/{region['url']}", "rb") as f:
        read = MmapSource(f)
        reader = Reader(read)
        head, meta = reader.header(), reader.metadata()
        if (head["min_zoom"], head["max_zoom"]) != (MIN_ZOOM, MAX_ZOOM) or head["tile_type"].name != "MVT" \
                or head["tile_compression"].name != "GZIP":
            errors.append(f"줌 또는 형식이 다름 {head}")
        if [x["id"] for x in meta["vector_layers"]] != ["roads"]:
            errors.append("레이어가 다름")
        length, props = collections.Counter(), {}
        largest, low, types = collections.Counter(), collections.defaultdict(set), collections.Counter()
        for (z, x, y), raw in all_tiles(read):
            largest[z] = max(largest[z], len(raw))
            tile = mapbox_vector_tile.decode(gzip.decompress(raw), default_options={"y_coord_down": True})
            if list(tile) != ["roads"]:
                errors.append(f"{z}/{x}/{y} 레이어 {list(tile)}")
                continue
            features = tile["roads"]["features"]
            if z < MAX_ZOOM:
                low[z].update(v["id"] for v in features)
                types.update(v["geometry"]["type"] for v in features)
                continue
            if tile["roads"]["extent"] != EXTENT:
                errors.append("extent가 다름")
            # 타일 변 위에 놓인 선도 세도록 아주 조금 넓게 자른다 (두 타일에 겹쳐 세지만 짧아지지는 않는다)
            box = (-0.01, -0.01, EXTENT + 0.01, EXTENT + 0.01)
            for v, g in zip(features, shapely.clip_by_rect([shape(v["geometry"]) for v in features], *box)):
                length[v["id"]] += g.length
                props[v["id"]] = v["properties"]
                types[v["geometry"]["type"]] += 1
        places = {}
        for name, lat, lon, want in PLACES:
            if want == rid:
                raw = reader.get(MAX_ZOOM, *tile_of(lat, lon, MAX_ZOOM))
                fs = mapbox_vector_tile.decode(gzip.decompress(raw))["roads"]["features"] if raw else []
                places[name] = dict(collections.Counter(v["properties"]["highway"] for v in fs))
                if not fs:
                    errors.append(f"{name} 타일에 도로가 없음")
    b = region["bounds"]
    e7 = [head[k] / 1e7 for k in ("min_lon_e7", "min_lat_e7", "max_lon_e7", "max_lat_e7")]
    if not (b["west"] <= e7[0] and b["south"] <= e7[1] and b["east"] >= e7[2] and b["north"] >= e7[3]):
        errors.append("bounds가 파일의 범위를 담지 않음")

    missing = set(source) - set(props)
    group = collections.Counter()
    for i, (p, _) in source.items():
        for g in (p["highway"], *(["제한"] if p.get("access") in RED else [])):
            group[g, "원본"] += 1
            group[g, "타일"] += i in props
    # 일부 구간만 사라진 길: 좌표를 약 0.5m로 반올림한 차이보다 크게 짧아진 것
    short = [i for i, (_, n) in source.items() if i in props and length[i] < n * 0.98 - 3]
    changed = [i for i in props if i in source and props[i] != source[i][0]]
    must = {i for i, (p, _) in source.items() if must_keep(p)}
    critical = {z: len(must - (low[z] if z < MAX_ZOOM else set(props))) for z in range(KEEP_ZOOM, MAX_ZOOM + 1)}
    if any(critical.values()):
        errors.append(f"track·제한 도로가 빠진 줌 {critical}")
    if not set(types) <= {"LineString", "MultiLineString"}:
        errors.append(f"선이 아닌 형상 {types}")
    for label, bad in (("누락", missing), ("원본에 없음", set(props) - set(source)), ("짧아짐", short), ("속성이 다름", changed)):
        if bad:
            errors.append(f"{label} {len(bad)}개, 예: {sorted(bad)[:5]}")
    limited = {i for i, (p, _) in source.items() if p.get("access") in RED}
    zooms = {z: f"{len(low[z])} (제한 {len(low[z] & limited)})" for z in sorted(low)}
    return rid, dict(source=len(source), tiles=len(props), critical=critical, group=group, places=places,
                     zooms=zooms, largest=dict(sorted(largest.items())), bbox=e7, length=length, errors=errors)


def contains(region, lat, lon):
    """앱이 위치의 권역을 찾는 것과 같은 계산"""
    b = region["bounds"]
    if not (b["west"] <= lon <= b["east"] and b["south"] <= lat <= b["north"]):
        return False
    for ring in region["outline"]:
        inside, j = False, len(ring) - 1
        for i, a in enumerate(ring):
            c = ring[j]
            if (a[1] > lat) != (c[1] > lat) and lon < (c[0] - a[0]) * (lat - a[1]) / (c[1] - a[1]) + a[0]:
                inside = not inside
            j = i
        if inside:
            return True
    return False


def check_manifest(m):
    """앱이 목록을 받아들이는 조건"""
    errors = []
    if m["format"] != 1 or not m["attribution"]:
        errors.append("format 또는 attribution")
    if [r["id"] for r in m["regions"]] != [r["id"] for r in config()["regions"]]:
        errors.append("권역 목록")
    for r in m["regions"]:
        path, b = f"{OUT}/{r['url']}", r["bounds"]
        with open(path, "rb") as f:
            data = f.read()
        ok = (re.fullmatch("[a-z0-9][a-z0-9-]{0,40}", r["id"]) and r["name"] and type(r["version"]) is int and r["version"] > 0
              and isinstance(r["date"], str) and b["west"] < b["east"] and -85 < b["south"] < b["north"] < 85
              and r["bytes"] == len(data) and r["sha256"] == hashlib.sha256(data).hexdigest()
              and r["url"] == f"{r['id']}-{r['version']}.pmtiles"
              and all(len(g) >= 4 and g[0] == g[-1] and all(len(p) == 2 for p in g) for g in r["outline"])
              and all(shapely.Polygon(g).is_valid for g in r["outline"]) and sum(map(len, r["outline"])) < 1000
              and all(b["west"] <= x <= b["east"] and b["south"] <= y <= b["north"] for g in r["outline"] for x, y in g))
        if not ok:
            errors.append(r["id"])
    for name, lat, lon, want in PLACES:
        got = [r["id"] for r in m["regions"] if contains(r, lat, lon)]
        if got != [want]:
            errors.append(f"{name}: {got}")
    return errors


def main(pbf, work, *only):
    with open(f"{OUT}/manifest.json", encoding="utf-8") as f:
        manifest = json.load(f)
    assert set(only) <= {r["id"] for r in manifest["regions"]}, "없는 권역"
    errors = [f"manifest: {e}" for e in check_manifest(manifest)]
    print("manifest", "통과" if not errors else errors)

    ids, props, lines = read_source(pbf)
    tree = shapely.STRtree(lines)
    size = shapely.length(shapely.transform(lines, mercator))
    packed, jobs, areas = set(), [], {}
    for r in manifest["regions"]:
        with open(f"{work}/{r['id']}.area.geojson") as f:
            area = areas[r["id"]] = shape(json.load(f))
        whole = set(tree.query(area, predicate="contains"))
        source = {}
        for i in tree.query(area, predicate="intersects"):
            part = size[i]
            if i not in whole:   # 경계에서 잘린 길은 안쪽 부분의 길이와 비교한다
                part = shapely.length(shapely.transform(lines[i].intersection(area), mercator))
            if part > 0:
                source[ids[i]] = (props[i], part)
                packed.add(i)
        if not only or r["id"] in only:
            jobs.append((r, source))
        # 앱은 이 다각형 안에 완전히 들어가는 내장 강원 도로를 뺀다. 다각형이 팩의 범위를 벗어나면 안 된다.
        if not area.contains(shapely.unary_union([shapely.Polygon(g) for g in r["outline"]])):
            errors.append(f"{r['id']}: outline이 팩의 범위를 벗어남")
    for a in areas:
        for c in areas:
            if a < c and areas[a].intersection(areas[c]).area > 1e-9:
                errors.append(f"{a}와 {c}의 범위가 겹침")
    rest = [i for i in range(len(ids)) if i not in packed]
    print(f"원본 {len(ids):,}개 중 어느 팩에도 없는 도로 {len(rest):,}개", collections.Counter(props[i]["highway"] for i in rest))
    for i in rest:
        print("  ", ids[i], props[i], [round(float(x), 4) for x in lines[i].coords[0]])
    inside = shapely.STRtree([shapely.Polygon(g) for r in manifest["regions"] for g in r["outline"]])
    middle = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    gap = sorted(set(packed) - set(inside.query(middle, predicate="within")[0]))
    print(f"팩에는 있지만 중간점이 어느 outline에도 없는 도로 {len(gap):,}개 (시·도 경계를 안쪽으로 줄인 띠)")

    total = collections.Counter()
    with ProcessPoolExecutor(4) as pool:
        for rid, r in pool.map(check, jobs):
            print(f"\n[{rid}] 원본 {r['source']:,} 타일 {r['tiles']:,} track·제한 누락(줌별) {r['critical']}  bbox {r['bbox']}")
            print("  종류(원본/타일)", {g: f"{r['group'][g, '원본']}/{r['group'][g, '타일']}" for g in (*HIGHWAYS, "제한")})
            print("  줌별 도로 수", r["zooms"], "\n  줌별 가장 큰 타일(KB)", {z: n // 1000 for z, n in r["largest"].items()})
            print("  지점", r["places"])
            errors += [f"{rid}: {e}" for e in r["errors"]]
            total.update(r["length"])
    if not only:   # 경계를 넘는 길은 모든 팩을 봐야 전체 길이를 알 수 있다
        short = [ids[i] for i in packed if total[ids[i]] < size[i] * 0.98 - 3]
        print(f"\n모든 팩을 합쳐도 원본보다 짧은 길 {len(short)}개", short[:20])
    print("\n" + ("모두 통과" if not errors else "실패\n" + "\n".join(errors)))
    sys.exit(bool(errors))


if __name__ == "__main__":
    main(*sys.argv[1:])
