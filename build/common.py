"""제작과 검사가 함께 쓰는 값과 함수."""
import json
import os

from pyproj import Transformer
from shapely.ops import transform

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "out")

# 앱에 들어 있는 gangwon-imdo.geojson과 같은 도로 종류와 속성
HIGHWAYS = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "track")
KEYS = ("highway", "name", "surface", "tracktype", "access")
# 앱이 통행 제한으로 빨갛게 그리는 값
RESTRICTED = ("no", "private", "permit", "forestry", "agricultural", "military", "official")
# 승용차에 대한 제한을 적는 태그. 구체적인 것부터 본다.
VEHICLE_KEYS = ("motorcar", "motor_vehicle", "vehicle", "access")
MIN_ZOOM, MAX_ZOOM = 6, 14
# track과 출입 제한 도로는 이 줌부터 하나도 빠지면 안 된다
KEEP_ZOOM = 10
EXTENT = 4096


def car_access(tags):
    """팩의 access에 넣을 값. 승용차가 제한되면 그 제한 값, 아니면 원래 access(없으면 None)."""
    first = next((tags[k] for k in VEHICLE_KEYS if k in tags), None)
    # access가 제한이면 차량 태그가 yes여도 그대로 둔다. 제한 표시를 줄이지 않는다.
    return first if first in RESTRICTED else tags.get("access")


def is_critical(p):
    return p["highway"] == "track" or p.get("access") in RESTRICTED

_to_m = Transformer.from_crs(4326, 5179, always_xy=True).transform
_to_deg = Transformer.from_crs(5179, 4326, always_xy=True).transform


def meters(g):
    return transform(_to_m, g)


def degrees(g):
    return transform(_to_deg, g)


def config():
    with open(os.path.join(HERE, "regions.json"), encoding="utf-8") as f:
        return json.load(f)
