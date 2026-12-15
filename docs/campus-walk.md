# 고려대학교 세종캠퍼스 보행 경로 탐색

이 문서는 초기 캠퍼스 보행 프로젝트의 안내입니다. 전국 전기차 충전 경로 사이트를 보려면 [저장소 첫 화면](../README.md)으로 돌아가세요. 아래 명령은 모두 저장소 루트에서 실행합니다.

OSMnx로 캠퍼스 주변의 OpenStreetMap 보행망을 수집하고, Dijkstra/A* 구현에 사용할 NetworkX `MultiDiGraph`를 GraphML로 저장한다.

## 설치 및 실행

Python 3.11 이상이 필요하다. 저장소 루트에서 실행한다. PowerShell에서 가상환경을 활성화할 필요 없이 아래처럼 실행할 수 있다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_walk_graph.py
```

`uv`가 있다면 다음 방법도 가능하다.

```powershell
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.\.venv\Scripts\python.exe download_walk_graph.py
```

첫 수집에는 인터넷 연결이 필요하며, Overpass 서버 상태에 따라 수분 걸릴 수 있다. OSMnx 요청 로그가 콘솔에 표시된다. 서버 오류가 나면 잠시 뒤 같은 명령을 다시 실행한다. 성공한 응답은 `.cache/osmnx/`에 저장한다.

## 수집 범위와 옵션

- 기본 중심: **위도 36.6105229, 경도 127.2887154**. [OSM 대학 부지 객체](https://www.openstreetmap.org/way/227115256)의 [Nominatim 대표 좌표](https://nominatim.openstreetmap.org/lookup?osm_ids=W227115256&format=jsonv2)이며 정문 좌표는 아니다.
- 기본 `--dist 1500`: 중심에서 동서남북 각각 1,500m인 **약 3km × 3km의 사각형**. 원형 반경이나 실제 보행거리 1,500m 제한이 아니다.
- `network_type="walk"`: OSMnx의 보행 필터 사용.
- `retain_all=True`: 분리된 작은 보행망도 남긴다. 모든 정점 쌍 사이에 경로가 존재하는 것은 아니다.
- 방향과 다중 간선을 유지하며, 간선의 `length` 단위는 미터다. OSMnx의 기본 walk 모델은 보행 간선을 양방향으로 구성한다.

```powershell
# 범위를 동서남북 2km로 확대해 다른 파일에 저장
.\.venv\Scripts\python.exe download_walk_graph.py --dist 2000 --output data/ku_sejong_walk_2km.graphml

# 직접 중심 위도·경도를 지정
.\.venv\Scripts\python.exe download_walk_graph.py --center 36.6105229 127.2887154 --output data/custom.graphml

# 캐시 대신 새 응답을 요청하고 기존 결과 덮어쓰기
.\.venv\Scripts\python.exe download_walk_graph.py --no-cache --overwrite
```

기본 출력은 스크립트 위치 기준 `data/`에 저장한다. 직접 전달한 상대 `--output` 경로는 명령을 실행한 작업 디렉터리 기준이다. 기존 GraphML이나 메타데이터가 있으면 `--overwrite` 없이 덮어쓰지 않는다.

## 저장 결과

| 파일 | 내용 |
| --- | --- |
| `data/ku_sejong_walk.graphml` | 정점 좌표, 연결 관계, 미터 단위 길이, 도로 모양 및 OSM 속성 |
| `data/ku_sejong_walk.metadata.json` | 저장 시각(UTC), 수집 설정, 라이브러리 버전, 정점·방향 간선 수, 연결 요소 크기 |

메타데이터의 저장 시각은 OSM 데이터의 갱신 시각이나 고정된 과거 스냅샷 날짜가 아니다. 캐시를 사용하면 과거 요청의 응답을 재사용할 수 있다. 알고리즘 비교에는 한 번 저장한 동일한 GraphML을 사용한다.

단순화 과정에서는 도로의 곡선과 구간 길이를 보존한다. 출입구·차단시설·횡단보도 등 태그가 있는 정점과 보행 관련 도로 속성이 바뀌는 지점도 남긴다. `foot`, `access`, `surface`, `incline`, `wheelchair` 등의 값은 원본에 있는 경우에만 저장되며, 이 태그를 보존하는 것만으로 출입 제한이나 휠체어 이용 가능성이 검증되지는 않는다. 실제 출입구 및 누락된 보행로 확인, 제한 태그에 따른 경로 비용 처리는 후속 구현에서 수행한다.

## 그래프 다시 불러오기

저장소 루트에서 다음 코드를 실행하면 네트워크 요청 없이 그래프를 읽을 수 있다.

```python
import osmnx as ox

graph = ox.io.load_graphml("data/ku_sejong_walk.graphml")
print(graph.number_of_nodes(), graph.number_of_edges())

node_id = next(iter(graph.nodes))
node = graph.nodes[node_id]
print("위도:", node["y"], "경도:", node["x"])

for u, v, key, attributes in graph.edges(keys=True, data=True):
    # 같은 u, v 사이에도 key가 다른 간선이 있을 수 있다.
    print(u, v, key, attributes["length"])
    break
```

`length`를 가중치로 사용하면 최단 거리 문제를 구성할 수 있다. 노드의 `x/y`는 경도/위도이므로 단순 좌표 차이를 미터 거리로 사용하지 않는다. 병렬 간선은 알고리즘 구현에서도 보존하거나 명시적인 기준으로 선택해야 한다.

## 무작위 유고와 우회 경로 탐색

`simulate_incident.py`는 저장된 그래프를 읽어 다음 실험을 수행한다. 인터넷 연결은 필요하지 않다.

1. 가장 큰 강연결 요소에서 서로 다른 출발·도착 정점을 무작위로 선택한다. 직접 정점 ID를 지정할 수도 있다.
2. 직접 구현한 Dijkstra와 A*로 유고 전 최단 경로를 구한다.
3. **Dijkstra의 기존 경로 위 간선 하나를 균등 무작위로 선택**해 통행 불가로 처리한다. 그래프 전체에서 선택하는 방식은 아니다.
4. 선택한 물리 도로의 양방향을 막고, 같은 출발점에서 도착점까지 두 알고리즘을 처음부터 다시 실행한다.
5. 유고 전후 거리·확장 정점 수·탐색 시간과 실제 경로의 정점/간선 목록을 JSON으로 저장한다.

```powershell
# 기본 시나리오. 기존 결과가 있으면 갱신한다.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --seed 42 --overwrite

# 다른 출발점/도착점과 유고 위치를 무작위로 선택
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --seed 7 --output data/incident_seed7.json

# 출발점/도착점 고정: 이 ID들은 현재 저장된 캠퍼스 그래프의 정점이다.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --source 9826247435 --target 4637195833 --seed 42 --output data/fixed_trip.json

# 물리 도로 양방향 대신 방향 간선 하나만 차단
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --directed-only --output data/one_direction.json
```

같은 GraphML과 시드, 출발·도착 설정을 사용하면 같은 시나리오를 재현한다. 정점을 자동 선택할 때도 시드를 사용하므로, `--seed`를 바꾸면 출발점·도착점도 달라진다. 유고 위치만 바꾸려면 `--source`와 `--target`을 고정한다. JSON에는 입력 그래프의 SHA-256도 기록하며, 실행 시간은 실행할 때마다 달라질 수 있다.

유고는 **단일 물리 도로 구간의 완전 폐쇄**다. OSMnx 보행망에는 같은 길의 왕복 이동이 별도 방향 간선으로 존재하므로 기본적으로 선택 간선과 대응 역방향 간선을 함께 차단한다. 역방향의 key가 달라도 OSM ID 집합과 전체 도로 좌표열이 같으면 대응 간선으로 판별한다. 다른 병렬 도로는 유지한다. OSM ID가 없어 같은 도로임을 확인할 수 없으면 선택 간선만 막는다.

원본 GraphML과 메모리의 그래프에서 간선을 삭제하지 않고, 탐색 중 차단 목록을 건너뛴다. 우회 경로가 없으면 `found=false`, `distance_m=null`, 빈 경로를 반환한다. 실제 이동 중 위치를 추적하는 기능은 없으며, 유고 전후 모두 동일한 출발점에서 전체 경로를 재계산하는 실험이다.

### 알고리즘 구성

- `routing.py`: 우선순위 큐(`heapq`), 거리 갱신, `(u, v, key)` 단위 경로 복원을 직접 구현한다. NetworkX 최단 경로 함수는 테스트의 정답 비교에만 사용한다.
- Dijkstra의 우선순위는 누적 거리 `g(n)`, A*는 `g(n) + h(n)`이다. 두 알고리즘은 공통 탐색 코어를 사용한다.
- A*의 `h(n)`은 목적지까지의 대권거리(m)에 배율을 곱한다. 전처리에서 모든 간선에 대해 `배율 × 끝점 간 대권거리 ≤ length`가 되도록 배율을 정해 과대평가를 방지한다. 길이가 인위적으로 짧은 그래프에서도 최단 비용이 유지되고, 배율이 0이면 Dijkstra와 같은 탐색이 된다.
- `expanded_nodes`는 오래된 큐 항목을 제외하고 꺼내 처리한 정점 수이며 도착점도 포함한다. `relaxed_edges`는 더 짧은 거리를 발견해 갱신한 횟수다.
- `elapsed_ms`는 탐색·휴리스틱 계산·경로 복원 시간이다. 파일 읽기, 그래프 전처리, 유고 선택 및 JSON 저장은 제외한다. 단일 실행의 시간만으로 일반적인 성능 우위를 결론내리지 않는다.

현재 저장된 캠퍼스 그래프에서 기본 시드 42의 실행 결과:

| 상태 | 거리(m) | Dijkstra 확장 정점 | A* 확장 정점 |
| --- | ---: | ---: | ---: |
| 유고 전 | 1,526.89 | 2,930 | 780 |
| 유고 후 | 1,533.13 | 2,936 | 791 |

`(9826247436, 9826247440, 0)` 구간과 역방향을 차단했으며, 우회 추가 거리는 약 **6.24m**다. 기본 결과 파일은 `data/incident_result.json`이다. OSM 데이터를 새로 수집하면 결과가 달라질 수 있다.

### 검증

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

작은 그래프에서 NetworkX 기준 최단거리와 결과를 비교하고, 병렬 도로, 역방향 key 차이, 무경로, 동일 출발·도착, 0비용 간선, 음수·비유한 길이 거부, 원본 그래프 보존을 검증한다.

## 거리와 계단을 함께 고려하는 경로 탐색

`pareto_routing.py`는 **총거리**와 **계단 구간 길이**를 각각 최소화한다. 두 값이 모두
같거나 더 작은 대안이 있고 하나 이상이 더 작다면 그 경로를 제외한다. 이렇게 얻은
파레토 최적 비용 조합마다 대표 경로 하나를 반환하며, 좌표가 같은 병렬 길도 간선 key로
구분한다. 목적지에 도달할 수 없으면 빈 목록을 반환한다.

탐색은 다목적 Dijkstra를 사용한다. 누적 거리가 짧은 후보부터 꺼내고 거리가 같으면
계단 구간이 짧은 후보를 먼저 꺼낸다. 같은 정점까지 더 짧거나 같은 거리로 오면서
계단도 더 적게 지나는 경로가 이미 있으면 해당 후보를 건너뛴다.

계단 구간은 OSM의 `highway=steps`로 판별한다. 구간 길이는 간선마다 마이크로미터
단위 정수로 반올림해 합산한다. 계단 태그가 있는 간선의 길이 전체가 계단 비용에
포함된다. 계단 길이 0m는 경로에 지도에 등록된 계단 구간이 없다는 뜻이다.
단수, 경사, 턱은 이 실험의 비용에 포함하지 않는다.

```powershell
# 교내 두 정점 사이의 파레토 경로와 실제 정점·간선 목록을 출력
.\.venv\Scripts\python.exe -X utf8 route_pareto.py --campus-only --source 11834945261 --target 9101351910

# 저장된 지도에서 같은 200쌍으로 교내와 전체 수집 범위를 비교
.\.venv\Scripts\python.exe -X utf8 benchmark_pareto.py --pairs 200 --seed 42 --repeats 5 --overwrite
```

두 명령은 저장된 GraphML을 직접 읽으므로 오프라인에서 실행할 수 있다.
`--campus-only`는 OSM 캠퍼스 부지 경계인 `campus_boundary.geojson`에 완전히
포함되는 간선만 사용한다. 이 옵션을 생략하면 단일 경로 탐색은 GraphML 전체를
사용한다. 벤치마크는 교내에서 서로 도달할 수 있는 가장 큰 정점 집합에서 순서가
있는 200쌍을 무작위로 뽑아 두 범위에 똑같이 사용한다.

각 쌍을 5번 탐색해 중앙값을 구한 뒤 쌍별 중앙값의 중앙값과 95백분위수(P95)를
보고한다. P95는 쌍별 시간의 오름차순에서 `ceil(0.95 × 쌍 수)`번째 값이다.
측정 시간에는 탐색과 경로 복원이 포함되며, 파일 읽기, 경계 필터링, 라우터 준비,
예열과 결과 저장은 측정 범위 밖이다. 기본 결과 파일
`data/pareto_benchmark.json`에 입력 해시, 사용한 정점 쌍, 비용 조합, 탐색 시간이
기록된다.

## 웹에서 경로 비교

캠퍼스 길찾기 사이트는 출발·도착지 검색이나 지도 선택으로 거리 최단 경로와
거리·계단 절충안을 계산한다. 교내와 주변 10km × 10km 수집 범위를 바꿀 수 있고, 경로별 총거리,
계단 길이, 예상 보행 시간과 두 탐색 방식의 계산 시간을 확인할 수 있다.

```powershell
.\.venv\Scripts\python.exe -m http.server 8765 --bind 127.0.0.1 --directory sites/campus-walk/dist
```

브라우저에서 `http://127.0.0.1:8765/`를 연다. 탐색은 브라우저 안에서 실행된다.
사이트용 그래프는 캠퍼스 중심에서 동서남북 각각 5km인 범위를 별도 파일에 수집한다.

```powershell
.\.venv\Scripts\python.exe -X utf8 download_walk_graph.py --dist 5000 --output data/ku_sejong_walk_5km.graphml
.\.venv\Scripts\python.exe -X utf8 sites/campus-walk/export_data.py
```

주변 장소를 검색해 선택하면 탐색 범위가 필요에 따라 주변으로 전환된다. 이름이
검색 목록에 없는 곳은 지도에서 선택할 수 있다. 선택한 위치는 가까운 보행망 정점에
연결된다.

## 참고 및 데이터 출처

- [OSMnx 공식 API 문서](https://osmnx.readthedocs.io/en/stable/user-reference.html)
- [Boeing (2017), OSMnx 논문](https://doi.org/10.1016/j.compenvurbsys.2017.05.004)
- 데이터: © OpenStreetMap contributors, [ODbL 및 출처 표시 안내](https://www.openstreetmap.org/copyright)
