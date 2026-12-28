# 만드는 방법

이 폴더의 스크립트는 [MIT](LICENSE), 만든 자료는 [ODbL 1.0](../ODBL-NOTICE.md)이다.

- `build.py`: 권역별 도로 지도 9개와 `manifest.json`
- `verify.py`: 만든 지도를 원본과 비교
- `make_places.py`: 지명 `places.pmtiles`와 `villages.tsv`
- `apply_access.py`: `gangwon-imdo.geojson`의 통행 제한 값을 지도와 같은 규칙으로 고침
- `bundled_outline.py`: `gangwon-outline.json`
- `common.py`, `regions.json`: 함께 쓰는 값, 권역과 버전

## 다시 만들기

필요한 것: `osmium-tool`, `tippecanoe`(2.79.0으로 만듦), 파이썬 3.12

```sh
# build 폴더에서 실행한다. W는 작업 폴더(원본 약 300 MB, 중간 파일 약 1 GB)
W=../work
PBF=$W/south-korea-261225.osm.pbf
mkdir -p $W/places
curl -fL -o $PBF https://download.geofabrik.de/asia/south-korea-261225.osm.pbf
curl -fL -o $PBF.md5 https://download.geofabrik.de/asia/south-korea-261225.osm.pbf.md5
python3.12 -m venv $W/venv
$W/venv/bin/pip install shapely==2.2.0 pyproj==3.8.0 osmium==4.4.0 pmtiles==3.8.2 mapbox-vector-tile==2.3.0
$W/venv/bin/python build.py  $PBF $W/work    # 결과는 ../out
$W/venv/bin/python verify.py $PBF $W/work    # "모두 통과"가 나와야 한다
$W/venv/bin/python make_places.py $PBF $W/work $W/places
```

원본의 sha256은 `d0fdb4da54572e78f2903fda58b0f1ee4a506cd0da8b59848f7bf8febc18e4ba`다. Geofabrik은 날짜가 붙은 옛 파일을 얼마 뒤 지운다. 그때는 `../data`에 있는 완성 파일을 쓴다.

결과는 `../out`(지도와 `manifest.json`)과 `$W/places`(지명)에 생기고, 저장소의 완성 파일인 `../data`는 바뀌지 않는다. `../data/SHA256SUMS`의 값과 비교한다.

강원 예비 지도의 도로를 OSM에서 처음 뽑은 스크립트는 남아 있지 않다. 그래서 `gangwon-imdo.geojson`은 완성 파일로 제공한다. 그 뒤의 두 단계는 다음과 같다.

```sh
$W/venv/bin/python apply_access.py $PBF <gangwon-imdo.geojson> <새 파일>
python3 -I bundled_outline.py <gangwon-imdo.geojson> <새 gangwon-outline.json>
```

- 한 권역만 만들거나 검사하려면 `build.py`와 `verify.py` 명령 끝에 권역 `id`를 적는다. 나머지 권역의 파일과 `manifest.json`이 `../out`에 있어야 하므로, 처음이면 `../data`에서 복사한다.
- 파일이 바뀌면 `regions.json`에서 그 권역의 `version`을 올린다. 같은 버전 번호로 내용이 달라지거나 버전이 낮아지면 `build.py`가 멈춘다.
- 시·도가 통합되거나 이름이 바뀌면 `build.py`가 멈춘다. `regions.json`의 `admin`을 고친다.

## 팩의 내용

- PMTiles v3, MVT, gzip, 줌 6~14, 레이어 `roads`, 선만 들어 있다.
- 도로 종류: `motorway` `trunk` `primary` `secondary` `tertiary` `unclassified` `track`. 앱의 `gangwon-imdo.geojson`과 같다.
  진출입로(`*_link`), `residential`, `service`는 없다.
- 속성: `highway` `name` `surface` `tracktype` `access`. 없으면 넣지 않는다. `access`를 빼면 OSM 값 그대로다.
- 피처 id는 OSM way 번호다. 앱은 쓰지 않지만, 배포할 파일 그대로 누락을 검사하려고 남겼다 (용량의 약 15~20%).
- 범위: OSM 시·도 경계(admin_level=4)에서 도로를 자른다. 바다를 포함한 경계라 섬이 모두 들어간다. 겹치는 여유분은 없다.
  시·도 경계 밖(군사분계선 부근)의 도로 17개는 어느 팩에도 없다. 번호는 `verify.py`가 출력한다.

### 출입 제한 (`access`)

**`access`는 OSM의 access 태그와 다를 수 있다.** 승용차가 제한되는 길을 앱이 빨간 점선으로 그리도록 다음 규칙으로 정한 값이다.

1. `motorcar` → `motor_vehicle` → `vehicle` → `access` 순서로 보고, 처음 나오는 값이 `no` `private` `permit` `forestry` `agricultural` `military` `official` 중 하나면 그 값을 넣는다.
2. 아니면 원래 `access`를 그대로 둔다. 차량 태그가 `yes`여도 `access`가 제한이면 제한으로 남긴다.

2026-12-25 자료에서는 430개의 값이 원래와 다르다(어느 팩에도 없는 도로 포함). 405개는 새로 제한이 됐고, 25개는 이미 제한이던 길의 값이 더 구체적인 태그의 값으로 바뀌었다.
시간제(`:conditional`)와 차로별(`:lanes`) 제한은 반영하지 않는다. OSM에 제한이 적혀 있지 않은 길은 실제로 막혀 있어도 표시되지 않는다.

제한 값을 바꾸면 `common.py`, `verify.py`, `gangwon-imdo.geojson`을 함께 고친다.

### 줄인 것

| 줌 | 내용 |
|---|---|
| 6~7 | `motorway`~`secondary`와 출입 제한 도로만 |
| 8~9 | 모든 종류. 타일 좌표 한 칸보다 짧아 점이 되는 길은 빠진다 |
| 10~13 | `track`과 출입 제한 도로는 모두 있다. 점이 될 만큼 짧은 길은 1.5칸(화면에서 약 0.2pt)으로 늘여 남겼다. 나머지 종류는 그런 길이 빠진다 |
| 14 | 모든 도로. 모양을 단순화하지 않는다 |

줌 6~13은 선 모양을 단순화한다. 줌 14의 좌표 한 칸은 약 0.5m다 (앱의 GeoJSON은 소수점 5자리, 약 1m).

## manifest.json

`license`와 `sourceTimestamp`(pbf 머리말의 UTC 시각)는 자료 설명용이고 앱은 쓰지 않는다. `date`는 그 시각의 UTC 날짜다. 한 권역만 다시 만들면 `sourceTimestamp`는 마지막에 쓴 pbf의 시각이고, 권역별 기준일은 `date`에 있다.
`outline`은 시·도 경계를 300m 안으로 줄여 단순화한 것이다. 그래서 경계에서 약 300m 안의 위치는 어느 권역으로도 판정되지 않을 수 있다.

## 출처

© OpenStreetMap contributors. 자료는 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)을 따른다([OpenStreetMap 저작권 안내](https://www.openstreetmap.org/copyright)). Geofabrik의 South Korea 추출본으로 만들었다.
