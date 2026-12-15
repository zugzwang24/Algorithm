# 전기차 충전 경로 탐색 · 실행 및 실험 가이드

전기차가 목적지에 가장 빨리 도착하려면 어느 도로로 가고, 어디서 얼마만큼 충전해야 할까? 전국 OSM 자동차 도로와 한전 충전소 자료를 연결하고, **주행시간 + 대기시간 + 충전시간**을 기준으로 경로를 비교했다. 충전비와 주행 중 대기 변화는 별도 실험으로 다룬다.

[프로젝트 요약](../../README.md) · [연구 보고서](REPORT.md) · [실험별 원시 결과](experiments/)

## 1. 처음이라면 랜드마크 실험부터 열기

Git과 Python이 있는 컴퓨터에서 다음을 실행한다. 예시는 PowerShell 기준이다. 이미 저장소를 내려받았다면 저장소 루트에서 마지막 줄만 실행하면 된다.

```powershell
git clone https://github.com/zugzwang24/Algorithm.git
cd Algorithm
python sites/ev-routing/serve.py --landmarks-only
```

터미널을 열어 둔 채 브라우저에서 [랜드마크 복수 충전 실험](http://127.0.0.1:8765/landmarks.html)을 연다. 이 모드는 저장소에 포함된 [서남권·동해안 후보 도로망](experiments/multistop-landmark-networks.json)을 사용하므로 **전국 DB 다운로드, API 키, 추가 Python 패키지가 필요 없다.** 배터리 조건이나 시드를 바꾸면 네 알고리즘이 다시 계산한다. `127.0.0.1`은 지금 서버를 실행한 컴퓨터를 가리킨다. 종료하려면 터미널에서 `Ctrl+C`를 누른다.

**먼저 볼 예시** — 전주역 → 목포역, 출발 잔량 25%, 충전소 도착 여유 5%, 고잔량 감속, 잔량 간격 1%포인트, 시드 4를 고르고 **네 알고리즘 비교**를 누른다. 네 방법 모두 한옥마을 공영주차장을 고른다. 다익스트라와 두 A*는 24.992 kWh를 충전하고 3시간 11분 6초가 걸린다. Greedy는 27.104 kWh를 충전하고 3시간 50분 58초가 걸린다. 같은 충전소를 골라도 주행 구간과 충전량을 함께 비교해야 하는 예다. 표의 **이번 계산**은 프로그램이 답을 구한 시간이며, **여정 소요시간**은 차량의 예상 주행·대기·충전시간을 합한 값이다.

<a name="지도에서-경로-비교"></a>

## 2. 전국 지도와 주행 시뮬레이션 열기

임의 출발지·도착지의 경로 계산은 로컬 전국 도로 DB를 읽는다. 아래 파일은 크기와 원본 자료 관리 때문에 Git에 포함하지 않는다. 직접 만들려면 [전국 데이터 준비](#data-setup)를 따른다.

| `data/ev/processed/`에 두는 파일 | 용도 |
| --- | --- |
| `road-graph.sqlite` | 필수. OSM 자동차 도로와 방향·회전 제약. 실험 스냅샷 약 2.03 GB |
| `kepco-chargers-with-coordinates.csv` | 필수. 충전소·충전기 ID, 좌표, 정격 출력 |
| `station-connections.csv` | 필수. 위 도로 DB에 대응하는 충전소 진입·출차 연결 |
| `osm-places.csv` | 선택. OSM 장소명 검색을 확장한다. 없으면 기본 지명·충전소·좌표 검색만 사용한다 |

자료를 준비한 뒤 저장소 루트에서 서버를 실행한다. 랜드마크 모드가 이미 실행 중이면 먼저 종료한다.

```powershell
python sites/ev-routing/serve.py
```

| 서버 실행 후 열 화면 | 무엇을 해 볼 수 있나 |
| --- | --- |
| [전국 경로 지도](http://127.0.0.1:8765/) | 장소 검색·좌표 입력·지도 클릭으로 출발지와 목적지를 지정한다. 차량과 출발 잔량을 정하고 **경로 비교**를 누르면 충전소, 충전량, 도착 잔량, 주행·대기·충전시간과 예상 요금이 나온다. 기본 예시는 서울역 → 고척스카이돔, 9%, 시드 2다. |
| [전국 경로 지도](http://127.0.0.1:8765/)의 **시드 10개 비교** | 같은 후보망에서 시드별로 시간 우선·비용 우선 계획을 비교한다. 그래프·평균·최대 차이로 전체 결과를 본 뒤 표에서 충전소와 충전량을 확인한다. |
| [탐색 시연](http://127.0.0.1:8765/#search-demo) | 설명용 가상 도로망에서 정점·도로·잔량을 단계별로 따라가고, 검토한 후보와 최종 주행 경로를 구분해 본다. |
| [랜드마크 실험](http://127.0.0.1:8765/landmarks.html) | 준비된 12개 방향별 여정에서 복수 충전을 허용하고 네 알고리즘을 실행한다. 전국 지도와 같은 서버에서 열 수 있다. |
| [대기 변화에 따른 완주 비교](http://127.0.0.1:8765/#queue-study) · [충전소 도착 직전 대기 급증](http://127.0.0.1:8765/#queue-arrival-shock) | 최초 계획을 유지한 차량과 도중에 충전소를 바꾼 차량의 완주 기록, 예비 충전소에 도달할 잔량에 따른 결정을 확인한다. |

다른 폴더의 **전처리 완료 자료**를 쓰려면 `python sites/ev-routing/serve.py --data-dir "D:\ev\processed"`처럼 지정한다. 포트가 사용 중이면 `--port 8766`을 붙이고 링크의 포트도 바꾼다. 서버 계산은 로컬에서 수행하며 전국 지도의 OSM 배경 타일을 볼 때 인터넷을 사용한다. `web/index.html`을 파일로 열면 Python 경로 계산 API가 연결되지 않는다.

<a name="알고리즘-비교"></a>

## 3. 입력, 알고리즘과 결과 해석

**전국 지도와 랜드마크 실험은 서로 다른 질문을 다룬다.** 전국 지도에서는 원하는 좌표 사이에 충전소를 최대 한 곳 들르는 계획을 빠르게 비교한다. 같은 OSM 주행 구간을 준비한 뒤 최대 12개 충전소 후보에서 다익스트라·표준 A*·Greedy의 시간 우선 및 비용 우선 계획을 구한다. 랜드마크 실험에서는 미리 준비한 도로 구간을 여러 개 조합하고 충전도 여러 번 허용한다. 여기서 증분 충전 A*까지 포함한 네 알고리즘을 비교한다.

| 복수 충전 탐색기 | 어떤 계산을 하는가 |
| --- | --- |
| 다익스트라 | 지금까지 쓴 시간 `g`가 가장 짧은 상태부터 확인한다. 같은 조건에서 얻을 수 있는 최소시간의 비교 기준이다. |
| 표준 A* | 지금까지 쓴 시간에 남은 주행·필수 충전시간의 하한 `h`를 더해 `g + h`가 작은 상태부터 확인한다. 각 충전소에서 가능한 출발 잔량과 다음 도로의 조합을 만든다. |
| Greedy Best-First | 앞으로 남았다고 추정한 시간 `h`가 작은 상태부터 확인한다. 이미 들인 시간은 우선순위에 포함하지 않아 빠르게 답을 찾아도 전체 여정은 더 길 수 있다. |
| 증분 충전 A* | 표준 A*와 같은 우선순위에서 **잔량 한 칸 더 충전**과 **현재 잔량으로 출발**을 분리한다. 같은 충전 상태를 여러 도로에서 재사용하며 충전 시작 시 대기를 한 번만 더한다. 이전 상태를 따라가 연속 충전을 한 번의 방문으로 합쳐 경로를 복원한다. |

- **배터리** — 레이 EV 14인치 기준 35.2 kWh, 복합 전비 5.1 km/kWh다. 10~80% 급속 충전 안내 시간 약 40분에서 평균 출력 약 37 kW를 추정했다. 실제 계산에는 차량 상한과 충전기 정격 중 작은 값을 쓴다. 고잔량 감속 실험에서는 80%부터 25 kW, 90%부터 15 kW로 제한한다. 이 감속 곡선은 실측 보정값이 아니다. 지도에서 차량 직접 설정을 선택하면 거리당 소비 0.18 kWh/km와 차량 상한 150 kW를 쓴다. [기아 제원](https://www.kia.com/kr/vehicles/ray-ev/specification) · [차량 설명서](https://ownersmanual.kia.com/full_pdf/TAMEV/2027/ko_KR)
- **잔량 간격과 여유** — 기본 격자 한 칸은 1%포인트다. 랜드마크 화면에서는 0.5%포인트도 고를 수 있고, 0.1%포인트는 실험 스크립트와 CLI에서 지원한다. 목적지 도착 최소 잔량은 5%, 실제로 충전을 시작할 때의 최소 잔량은 랜드마크 화면에서 0% 또는 5%를 고른다. 격자 간격과 최소 잔량은 서로 다른 값이다.
- **요금** — 전국 지도의 시간 우선 및 비용 우선 결과를 카드 한 장 안에서 비교한다. 별도 [복수 충전 비용 실험](experiments/multistop-time-price-comparison.json)은 충전기별 정격 출력 구간에 [한전 회원 안내 요금표의 보관값](web/charging-tariff.json)을 적용해 여정 중 구입한 전기의 비용을 추정한다. 최저 비용, 최단시간, 최단시간보다 최대 5분 늦는 범위에서의 최저 비용을 비교했다. 운영사별 현재 결제액·로밍 요금·통행료는 이 충전비에 포함하지 않는다.
- **최적성의 범위** — 다익스트라와 두 A*의 복수 충전 실험은 같은 후보망·잔량 간격·시드에서 총시간을 최소화하고, 같은 시간이면 충전 횟수가 적은 계획을 택한다. 두 값이 같아도 충전량이나 경로는 다를 수 있다. 전국 지도에서 ‘경로 없음’은 검색한 도로·충전소·탐색 한도 안에서 계획을 찾지 못했다는 뜻이다.

## 4. 주행 중 대기 변화와 재탐색

전국 지도에서 **경로 비교 → 주행 중 대기시간 변화 → 자동 주행 시작**을 누른다. 모의 2분마다 모든 충전소의 대기가 바뀌며, 같은 시드·충전소·모의 시각에는 차량이 어느 경로에 있든 같은 값이 적용된다. 독립 추첨은 대기를 다시 뽑고, 누적 대기열은 남은 대기가 줄어드는 중에 각 구간마다 25% 확률로 3~12분의 새 업무를 더한다. 현장 점유나 미래 대기에 대한 관측·예측 데이터는 사용하지 않는다.

**목적지까지 주행 정책 비교 → 도착 잔량과 대체 충전소를 고려하는 정책도 비교 → 선택한 시드에서 끝까지 계산**을 고르면 다음 세 차량의 완주시간, 충전비, 충전소 변경 횟수를 같은 시계에서 비교한다. 지도 자동차의 기본 재생과 이 완주 실험은 별도 기능이다.

1. **최초 계획 유지** — 처음 정한 충전소로 가서 도착 당시 대기를 적용한다.
2. **예상시간 우선 재탐색** — 주행 중 현재 위치·진행 방향·잔량과 갱신된 대기를 사용해 도착이 빨라 보이는 계획을 선택한다.
3. **잔량과 예비 충전소 고려** — 가능하면 목표 충전소에서 충전하지 않고도 예비 충전소에 5%를 남겨 도달할 수 있는 경로를 택한다. 같은 수준의 대안으로 바꿀 때는 3분 이상의 예상 이득을 요구한다. 도착해 줄에 서기 직전에도 예비 충전소까지의 잔량과 목적지까지의 예상 이득을 확인해 한 번 우회할 수 있다. 줄에 들어가면 대기를 확정한다.

60개 조건(3개 여정 × 2개 대기 모형 × 10개 시드)에서 **마지막 충전소에 도착한 시점에 다른 충전소까지 갈 잔량이 남은 경우**는 예상시간 우선 정책이 37건, 잔량 고려 정책이 58건이었다. 잔량 고려 정책을 쓰면 충전소 변경은 총 26회에서 13회로 줄었고, 목적지까지는 평균 3분 17초 더 걸렸다. 국립현대미술관 서울관에서 대기가 25분으로 급증한 별도 통제 실험에서는 도착 잔량 6.04%면 기다렸고, 7.04%면 전국은행연합회로 우회해 21분 39초 빨랐다. 예비 충전소 탐색은 직선 20 km 이내 가까운 6곳과 후보당 최대 7,500개 상태로 제한한다. 실제 가용성이나 정차 중 공조 소비, 여러 운전자의 동시 추천·예약은 이 모델에 반영하지 않았다.

[기본 완주 기록](experiments/queue-policy-finish.json) · [예비 충전소 정책](experiments/queue-policy-guarded.json) · [도착 시 대기 급증](experiments/queue-arrival-shock.json)

후속 실험에서는 기본 재탐색의 전환 기준만 바꿨다. 시드 2의 대전역 → 청주국제공항(독립 추첨)에서는 이득이 조금만 있어도 바꾸면 5회 변경 후 최초 계획보다 11분 54초 늦었다. 예상 이득 3분 이상을 요구하자 변경하지 않아 같은 시간에 도착했다. 같은 기준에서 서울역 → 고척스카이돔(누적 대기열)은 1회 변경해 4분 15초 빨랐다. 두 여정에 대한 결과이며 이 3분 기준을 모든 여정에 일반화하지 않는다. [대전 결과](experiments/queue-switch-controls-daejeon-airport.json) · [서울 결과](experiments/queue-switch-controls-seoul-gocheok.json)

<a name="data-setup"></a>

## 5. 전국 데이터 준비

<a name="확보한-데이터"></a>

### 원본 파일을 둘 위치

아래는 실험에 쓴 스냅샷이다. 공공데이터포털에서 내려받은 **한전 파일데이터 CSV**를 사용했다. 사이트 실행 중 한전 실시간 API를 호출하지 않는다. 링크에서 제공하는 판본이 바뀌면 파일명·열·행 수가 달라질 수 있다. 같은 수치를 재현하려면 같은 판본을 사용한다. 경로는 저장소 루트 기준이다.

| 출처 | 실험에서 쓴 경로와 기준 |
| --- | --- |
| [Geofabrik 대한민국 OSM](https://download.geofabrik.de/asia/south-korea/) | `data/ev/raw/osm/south-korea-261128.osm.pbf` · 2026-11-28 UTC |
| [한전 충전소 위경도](https://www.data.go.kr/data/15102458/fileData.do) | `data/ev/raw/chargers/kepco-stations-20251231.csv` · 좌표와 주소 |
| [한전 충전기 용량](https://www.data.go.kr/data/15039557/fileData.do) | `data/ev/raw/chargers/kepco-charger-capacity-20240603.csv` · 충전소 ID·충전기 ID·정격 출력 |
| [한전 충전기 코드](https://www.data.go.kr/data/15114166/fileData.do) | `data/ev/raw/chargers/kepco-charger-codes-20230531.csv` · 공용 등 이용 분류 |

<a name="전처리-실행"></a>

### 원본에서 전국 지도 만들기

Windows PowerShell에서 아래를 실행한다. 전처리에 쓰는 [패키지 목록](requirements.txt)은 지도 서버와 랜드마크 모드만 열 때는 설치할 필요가 없다. macOS/Linux에서는 같은 가상환경의 실행 파일이 `sites/ev-routing/.venv/bin/python`에 있다.

```powershell
python -m venv sites/ev-routing/.venv
$py = './sites/ev-routing/.venv/Scripts/python.exe'
& $py -m pip install -r sites/ev-routing/requirements.txt

& $py sites/ev-routing/join_chargers.py
& $py sites/ev-routing/build_graph.py
& $py sites/ev-routing/prepare_station_usage.py
& $py sites/ev-routing/match_chargers.py
& $py sites/ev-routing/extract_places.py
& $py sites/ev-routing/serve.py
```

- [한전 결합](join_chargers.py)은 충전소 ID로 좌표와 기기 정격 출력을 연결한다. [용도 분류](prepare_station_usage.py)는 충전소·충전기 ID 쌍으로 공용 여부를 확인하고 `kepco-station-usage.csv`를 쓴다.
- [그래프 생성](build_graph.py)은 OSM 노드·도로 구간과 방향별 추정 주행시간을 SQLite에 저장한다. 기존 DB는 덮어쓰지 않는다. 다른 파일을 만들려면 `--output`을 사용한다.
- [충전소 연결](match_chargers.py)은 주차장·진입로 형상, 통행 방향과 도로 연결성을 검사한다. `station-connections.csv`에는 연결 도로의 양 끝과 진입·출차 가능한 방향이, `station-connection-candidates.csv`에는 검토한 후보와 판정 이유가 남는다. 단일 교차점 정적 회전 제한을 적용하며 여러 도로를 경유하는 회전 제한이나 시간대별 통행 제한은 경로 계산에 모두 반영되지 않는다.
- [장소 검색 목록 생성](extract_places.py)은 OSM 명칭과 좌표를 `osm-places.csv`에 저장한다. [OpenStreetMap 저작자와 라이선스](https://www.openstreetmap.org/copyright)

<a name="전국-스냅샷-결과"></a>

**이 스냅샷의 확인값** — 도로 노드 9,523,275개, 방향 간선 18,826,175개. 한전 좌표와 출력이 결합된 4,492개 충전소(10,123기) 중 자동 연결 476곳(762기), 검토 대기 3,958곳(9,194기), 미연결 58곳(167기)이다. 지도는 자동 연결분만 경로에 사용한다. 476곳 중 4곳은 OSM 충전 지점을 이용했고 472곳은 진입로 형상에서 추정했다. 공용 코드가 확인된 곳은 463곳이다. 이것이 전국 충전소 총수이거나 현장 개방을 확인했다는 뜻은 아니다. [접근 근거 감사](experiments/station-access-audit.json)

## 6. 실험을 다시 돌리거나 결과 읽기

**전국 데이터 없이도** 아래 한 질의와 증분 A* 벤치마크를 실행할 수 있다. 기본 예제는 대전시청 → 부산시청이다. `--max-stops 1`을 더하면 충전 횟수를 한 번으로 제한할 수 있다.

```powershell
python sites/ev-routing/multi_stop_optimizer.py sites/ev-routing/experiments/ray-multi-stop-daejeon-busan.json --algorithm incremental-astar --seed 4
python sites/ev-routing/run_incremental_charge_benchmark.py --output sites/ev-routing/experiments/incremental-recheck.json
```

| 살펴볼 질문 | 실험과 결과 |
| --- | --- |
| 가까운 충전소가 최선인가? | [랜드마크 1회 충전 비교](experiments/landmark-nearest-comparison.json). 대기 시드가 있고 실제 선택지가 두 곳 이상인 70조건에서 가까운 곳은 19조건에서 최소시간과 같았다. 두 방식의 평균 차이는 29분 44초였다. |
| 복수 충전을 허용하면 탐색기는 얼마나 다른가? | [기존 1,738조건](experiments/multistop-stop-tiebreak-comparison.json) · [증분 A* 경로 복원과 측정](experiments/incremental-charge-comparison.json). 1,738은 서로 다른 여정 수가 아니라 잔량·대기 조건을 포함한 실행 건수다. |
| 두 독립 권역에서 최소시간을 재현했나? | [랜드마크 모델별 비교](experiments/battery-sensitivity-landmarks.json). 12개 방향별 여정 × 출발 잔량 3종 × 대기 11종 × 모델 6종의 2,376건에서 다익스트라·표준 A*·증분 충전 A*의 최소시간과 충전 횟수가 일치했다. 여유 5%·고잔량 감속·1%포인트 설정의 복수 충전 277건에서 표준 A*와 증분 A*의 질의시간 중앙값은 112.86 ms와 6.97 ms였다. |
| 배터리 잔량을 더 잘게 계산하면? | [396조건의 세 격자 비교](experiments/landmark-tenth-grid-comparison.json). 1→0.5%포인트에서는 272건이 빨라지고 124건이 같았다. 0.5→0.1%포인트에서는 전부 빨라졌고 평균 22.6초, 최대 57.7초 단축됐다. 증분 A* 계산시간 중앙값은 12.28 ms에서 63.62 ms로 늘었다. |
| 도로와 후보 수를 바꾸면? | [도로 유형·잔량·후보 수 비교](experiments/road-profile-performance.json) · [권역별 시간·거리 도로 대안](experiments/landmark-road-alternatives-comparison.json) · [부산역–불국사주차장 도로 좌표](experiments/busan-bulguksa-road-traces.geojson). 고속도로 우선·무료도로 우선·최소시간 비교는 전용 배치 실험이다. |
| 비용을 함께 고려하면? | [충전기별 요금과 여정별 시간·비용](experiments/multistop-time-price-comparison.json). 최소시간보다 최대 5분 더 걸려도 되는 계획은 1,738조건 평균에서 약 106원을 절약하고 22초 더 걸렸다. |
| 초기 고속도로 여정의 실패는 어떻게 달라졌나? | [초기 실험](experiments/charging-strategies.json) · [도로 탐색 수정 후](experiments/charging-strategies-after.json) · [충전소 출차 구간 탐색 수정 후](experiments/charging-strategies-with-exit-recovery.json). 이 비교는 초기 60 kWh 차량을 사용했다. |

**재현용 코드** — [충전 1회·복수 비교](run_multi_stop_benchmark.py), [세 탐색기 비교](run_multi_stop_algorithm_comparison.py), [충전비 비교](run_charging_tradeoff_comparison.py), [독립 권역 후보 재생성](build_landmark_networks.py), [배터리 조건](run_battery_sensitivity.py), [0.1%포인트 후속 실험](run_tenth_grid_benchmark.py), [충전소 진입 근거](audit_station_access.py). 배터리 조건 중 충전기 출력을 바꾸는 실험과 기기별 충전비 재계산에는 한전 결합 파일이 필요하다. 독립 권역의 도로 후보를 새로 만들려면 전국 도로·연결 자료가 필요하다.

아래는 원본 실험과 같은 입력으로 별도 JSON을 만드는 PowerShell 예시다. 첫 명령의 두 후보망은 저장소에 들어 있다.

```powershell
$exp = 'sites/ev-routing/experiments'
$networks = @("$exp/multistop-existing-networks.json", "$exp/multistop-regional-network.json")
python sites/ev-routing/run_multi_stop_algorithm_comparison.py @networks --output "$exp/algorithm-recheck.json"

# 아래 두 실험에는 전처리한 한전 충전기 CSV도 필요하다.
python sites/ev-routing/run_charging_tradeoff_comparison.py @networks --output "$exp/price-recheck.json"
python sites/ev-routing/run_battery_sensitivity.py --suite landmarks --output "$exp/landmark-recheck.json"
```

0.1%포인트 후속 실험은 `python sites/ev-routing/run_tenth_grid_benchmark.py`로 다시 실행한다. 이 명령은 저장소에 포함된 후보망과 보관된 1·0.5%포인트 결과를 읽고 `landmark-tenth-grid-comparison.json`을 다시 쓴다.

주행 중 대기를 다시 계산하려면 전국 지도 서버를 켜 두고 다른 터미널에서 다음 중 원하는 실험을 실행한다. Node.js가 필요하다. 기본 출력 경로를 쓰는 명령은 해당 실험 결과 JSON을 다시 쓴다.

```powershell
node sites/ev-routing/run_queue_policy_benchmark.mjs http://127.0.0.1:8765
node sites/ev-routing/run_guarded_queue_benchmark.mjs
node sites/ev-routing/run_arrival_queue_shock.mjs
node sites/ev-routing/run_switch_control_cases.mjs http://127.0.0.1:8765 daejeon-airport
```

측정된 질의시간은 준비된 후보망에서 해를 구하고 경로를 복원하는 데 든 시간이다. 전국 그래프를 만드는 시간, 화면 표시 시간, CPU 사용률과는 별도다. 실험별 후보 구성과 하드웨어·반복 조건, 실패 사례는 [연구 보고서](REPORT.md)와 각 JSON의 설정을 참고한다.
