# 임도록 지도 자료 (Imdorok map data)

[English](#english)

iOS 앱 임도록에 들어 있는 대한민국 도로 지도와 지명 자료입니다. OpenStreetMap 자료를 가공해 만들었습니다. 완성된 파일은 [data/](data/)에서 무료로 받을 수 있고, 만드는 스크립트는 [build/](build/)에 있습니다.

## 출처와 라이선스

© OpenStreetMap contributors

| 폴더 | 라이선스 |
|---|---|
| `data/`의 자료 | [Open Database License(ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| `build/`의 만드는 스크립트 | [MIT](build/LICENSE) |

자료는 앱의 이용 조건과 별도로 ODbL에 따라 쓰고, 고치고, 나눌 수 있습니다. 자세한 내용은 [ODBL-NOTICE.md](ODBL-NOTICE.md)와 [OpenStreetMap 저작권 안내](https://www.openstreetmap.org/copyright)에 있습니다.

## 파일

| 파일 | 내용 |
|---|---|
| `<권역>-1.pmtiles` 9개 | 권역별 도로 지도. PMTiles v3, 벡터 타일, 줌 6~14 |
| `manifest.json` | 권역의 이름, 범위, 크기, sha256 |
| `places.pmtiles` | 시·군, 읍·면, 마을, 봉우리, 고개 이름과 글자가 피할 통행 제한 길 |
| `villages.tsv` | 마을의 위도, 경도, 이름(탭으로 나눔) |
| `gangwon-imdo.geojson`, `gangwon-outline.json` | 강원과 주변의 예비 도로 지도와 그 범위 |

크기와 sha256은 [data/FILES.tsv](data/FILES.tsv)에 있습니다. 저장소를 받은 뒤 `cd data && shasum -a 256 -c SHA256SUMS`로 확인합니다.

## 원본

- 받은 곳: [Geofabrik 대한민국 추출본](https://download.geofabrik.de/asia/south-korea.html) `south-korea-261225.osm.pbf`
- 자료 시각: 2026-12-25 21:21:35 UTC
- sha256: `d0fdb4da54572e78f2903fda58b0f1ee4a506cd0da8b59848f7bf8febc18e4ba`

강원 예비 지도를 처음 뽑은 날짜는 남아 있지 않습니다. 도로 49,313개가 모두 위 원본의 도로와 맞는 것을 확인하고 통행 제한 값을 고쳤습니다.

## 고친 내용

- **도로:** `motorway`, `trunk`, `primary`, `secondary`, `tertiary`, `unclassified`, `track`만 남겼습니다. 시·도 경계에서 잘라 권역별로 나눴습니다.
- **통행 제한:** `access`는 원본과 다를 수 있습니다. `motorcar`, `motor_vehicle`, `vehicle`, `access` 순서로 보고 처음 나오는 값이 제한이면 그 값을 넣었습니다.
- **축소 지도:** 줌 6~13은 선을 단순화하고 일부 도로를 뺐습니다. 아주 짧은 임도와 제한 도로는 사라지지 않게 조금 늘였습니다.
- **지명:** 이름이 없거나 한글로 쓸 수 없는 곳 등을 빼고, 읍·면은 행정복지센터 자리로 옮기고, 1 km 안의 같은 종류, 같은 이름은 하나로 합쳤습니다. 이름의 괄호와 빈칸을 없앴습니다. 정선의 고개 한 곳은 원본의 "회절령"을 "화절령"으로 고쳤습니다.

자세한 규칙과 다시 만드는 방법은 [build/README.md](build/README.md)에 있습니다.

## 주의와 문의

참고용 지도입니다. 빠지거나 실제와 다른 길이 있을 수 있고, 제한 표시가 없다고 통행할 수 있다는 뜻은 아닙니다. 통행 가능 여부는 현장에서 확인하세요.

문의: https://imdorok.github.io/ 또는 devfazerjin@gmail.com

---

## English

Road maps and place names of South Korea bundled with the iOS app Imdorok, made from OpenStreetMap data. The finished files are free to download from [data/](data/). The scripts that make them are in [build/](build/).

**Credit and license.** © OpenStreetMap contributors. The data in `data/` is available under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The scripts in `build/` are under the [MIT License](build/LICENSE). You may use, change and share the data under the ODbL, separately from the app's own terms. See [ODBL-NOTICE.md](ODBL-NOTICE.md) and the [OpenStreetMap copyright page](https://www.openstreetmap.org/copyright).

**Files**

| File | Contents |
|---|---|
| `<region>-1.pmtiles` (9 files) | Regional road maps. PMTiles v3, vector tiles, zoom 6 to 14 |
| `manifest.json` | Name, extent, size and SHA-256 of each region |
| `places.pmtiles` | Names of cities, towns, villages, peaks and passes, and the restricted roads that labels avoid |
| `villages.tsv` | Latitude, longitude and name of each village, separated by tabs |
| `gangwon-imdo.geojson`, `gangwon-outline.json` | Fallback road map of Gangwon and its surroundings, and its extent |

Sizes and SHA-256 values are in [data/FILES.tsv](data/FILES.tsv). After cloning, check with `cd data && shasum -a 256 -c SHA256SUMS`.

**Source.** [Geofabrik South Korea extract](https://download.geofabrik.de/asia/south-korea.html) `south-korea-261225.osm.pbf`, data as of 2026-12-25 21:21:35 UTC, SHA-256 `d0fdb4da54572e78f2903fda58b0f1ee4a506cd0da8b59848f7bf8febc18e4ba`. The first extraction date of the Gangwon fallback map was not recorded; all 49,313 of its roads were matched to this source.

**Changes.** Only seven road classes are kept, and roads are cut at province borders. `access` may differ from OSM: the first of `motorcar`, `motor_vehicle`, `vehicle`, `access` is used when it is a restriction. Lines are simplified and some roads left out below zoom 14, and very short tracks and restricted roads are slightly lengthened so they stay visible. Some place names are filtered out, spaces and brackets are removed from names, towns are moved to their local government office, and nearby duplicates are merged. The name of one pass in Jeongseon is corrected from "회절령" to "화절령".

**Rebuilding.** See [build/README.md](build/README.md) (Korean, with commands). The script that first extracted the Gangwon fallback map no longer exists, so that map is provided as a finished file.

**Notice.** For reference only. Roads may be missing or wrong, and a road without a restriction mark is not necessarily open. Check on site.

**Contact.** https://imdorok.github.io/ or devfazerjin@gmail.com
