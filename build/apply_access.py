"""내장 강원 지도의 access만 팩과 같은 규칙으로 고친다. 좌표와 도로 종류가 원본 way 하나와만 맞는 도로만 바꾼다.
사용법: python apply_access.py <pbf> <gangwon-imdo.geojson> <새 파일>"""
import collections
import json
import math
import sys

import osmium

from common import HIGHWAYS, RESTRICTED, car_access

TOLERANCE = 1.05e-5   # GeoJSON의 소수점 5자리 한 칸
pbf, source, target = sys.argv[1:]
with open(source, encoding="utf-8") as f:
    text = f.read()
data = json.loads(text)
dump = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":"))
assert dump(data) == text, "다시 저장하면 바이트가 달라지는 형식"


def cell(p):
    return math.floor(p[0] * 1e4), math.floor(p[1] * 1e4)


ways = collections.defaultdict(list)
for w in osmium.FileProcessor(pbf).with_locations().with_filter(osmium.filter.KeyFilter("highway")):
    if w.is_way() and w.tags["highway"] in HIGHWAYS:
        points = [(n.lon, n.lat) for n in w.nodes]
        ways[cell(points[0])].append((w.id, dict(w.tags), points))

used, changes, unmatched = set(), [], []
for f in data["features"]:
    line, p = f["geometry"]["coordinates"], f["properties"]
    x, y = cell(line[0])
    hits = [w for dx in (-1, 0, 1) for dy in (-1, 0, 1) for w in ways.get((x + dx, y + dy), ())
            if w[1]["highway"] == p["highway"] and len(w[2]) == len(line)
            and all(abs(a[0] - b[0]) <= TOLERANCE and abs(a[1] - b[1]) <= TOLERANCE for a, b in zip(w[2], line))]
    if len(hits) != 1 or hits[0][0] in used:
        unmatched.append(line[0])
        continue
    number, tags, _ = hits[0]
    used.add(number)
    new = car_access(tags)
    if new in RESTRICTED and new != p.get("access"):
        changes.append((number, p["highway"], p.get("name"), p.get("access"), new, line[0]))
        p["access"] = new
with open(target, "w", encoding="utf-8") as f:
    f.write(dump(data))
print("도로", len(data["features"]), "way와 맞은 것", len(used), "맞추지 못한 것", len(unmatched), unmatched[:20])
print("바꾼 도로", len(changes), "그중 새로 빨간 것", sum(c[3] not in RESTRICTED for c in changes))
for c in changes:
    print("  ", *c)
