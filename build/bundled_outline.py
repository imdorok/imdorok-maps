#!/usr/bin/env python3
"""앱에 들어 있는 강원 지도의 범위(gangwon-outline.json)를 GeoJSON에서 만든다.

위도 0.05°(약 5.5 km) 간격으로 도로가 있는 가장 서쪽과 동쪽을 이어 다각형 하나로 만든다.
사용법: python3 -I bundled_outline.py <gangwon-imdo.geojson> <새 gangwon-outline.json>
"""
import json
import sys

source, target = sys.argv[1:]
STEP = 0.05

rows = {}
with open(source, encoding="utf-8") as f:
    for feature in json.load(f)["features"]:
        for lon, lat in feature["geometry"]["coordinates"]:
            rows.setdefault(int(lat / STEP), []).append(lon)

west, east = [], []
for row in sorted(rows):
    lons = sorted(rows[row])
    if len(lons) < 50:   # 경계 밖으로 삐져나온 도로 끝은 뺀다
        continue
    lat = [row * STEP, (row + 1) * STEP]
    west += [[round(lons[0], 3), round(y, 3)] for y in lat]
    east += [[round(lons[-1], 3), round(y, 3)] for y in lat]

ring = west + east[::-1]
ring.append(ring[0])
with open(target, "w", encoding="utf-8") as f:
    json.dump([ring], f, separators=(",", ":"))
print(len(ring), "점", min(p[0] for p in ring), min(p[1] for p in ring), max(p[0] for p in ring), max(p[1] for p in ring))
