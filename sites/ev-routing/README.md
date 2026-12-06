# 전기차 충전 경로 탐색

전국 자동차 도로망과 실제 충전기 위치·정격 출력을 이용해 가장 가까운 충전소를 방문하는 경로와 총 도착시간이 가장 짧은 경로를 비교한다. 충전기 점유 상태와 대기시간은 실험 시나리오에서 지정한다.

## 지도에서 경로 비교

저장소 루트에서 서버를 실행하고 브라우저에서 [경로 비교 화면](http://127.0.0.1:8765/)을 연다.

```powershell
python sites/ev-routing/serve.py
```

차량 설정과 현재 잔량(%)을 선택한다. 직접 설정에서는 배터리 용량(kWh)을 입력할 수 있다. 출발지와 도착지는 장소 검색, 위도·경도 입력, 지도 클릭으로 고를 수 있다. 시드 1~10으로 대기 시나리오를 바꾼다. 같은 시드로 모의 시각별 충전소 대기를 재현할 수 있다. 지도와 경로 카드에서 주행·대기·충전 시간, 충전량, 목적지 도착 잔량을 확인한다.

기본 예시는 레이 EV가 잔량 9%로 서울역에서 고척스카이돔까지 이동하는 여정이며, 대기시간 시드는 2다. 레이 EV 설정에는 14인치 모델의 배터리 용량 35.2 kWh와 공인 복합 전비 5.1 km/kWh를 적용한다. 기아의 10~80% 급속 충전 안내 시간 약 40분에서 계산한 구간 평균 약 37 kW를 차량 충전 출력 상한의 근사값으로 사용한다. 실제 계산에 쓰는 출력은 충전기의 정격 출력과 이 상한 중 작은 값이다. [기아 레이 EV 제원](https://www.kia.com/kr/vehicles/ray-ev/specification) · [기아 레이 EV 사용 설명서](https://ownersmanual.kia.com/full_pdf/TAMEV/2027/ko_KR)

차량을 직접 설정하면 거리당 소비량 0.18 kWh/km와 차량 충전 출력 상한 150 kW를 적용한다. 기존 12개 여정 실험은 이 모델에서 배터리 용량을 60 kWh로 정해 실행했다. [실험 보고서](REPORT.md)

경로는 자동 연결된 한전 충전소 중 최대 12곳을 후보로 비교한다. 모델은 충전을 최대 한 번 허용하고, 목적지 최소 잔량은 5%다. 출발 시드의 대기는 0분 또는 3~30분이다. 단일 교차점의 정적 회전 제한을 반영하며, 여러 도로를 경유하는 회전 제한과 시간대별 규칙은 이 모델의 적용 범위 밖이다. 주행 경로와 장소 검색은 로컬 데이터로 계산하며, OSM 배경 지도 타일을 표시할 때 인터넷을 사용한다. [OpenStreetMap 출처 및 라이선스](https://www.openstreetmap.org/copyright)

## 알고리즘 비교

한 번의 경로 비교에 다익스트라, 표준 A\*, Greedy Best-First의 시간 우선과 충전비 우선 계획이 각각 나온다. 세 알고리즘에 같은 출발지·도착지, 배터리, 시드를 적용한다. 공통 A\* 도로 탐색으로 준비한 OSM 주행 구간을 사용하고, 그 구간들로 만든 후보 그래프에서 충전소 도착, 대기·부분 충전, 목적지 도착 상태를 탐색한다.

- **다익스트라**는 누적 시간 또는 누적 충전비 `g`가 가장 작은 상태를 먼저 탐색한다.
- **표준 A\***는 누적값 `g`와 남은 값의 하한 `h`를 더한 `g + h`로 탐색한다. 충전비 하한은 남은 충전량에 후보의 최저 단가를 곱해 계산한다.
- **Greedy Best-First**는 남은 값의 추정치 `h`로 탐색한다. 시간 모드의 `h`는 목적지까지 남은 직선거리를 모델의 최고 주행 속도로 나눈 값이다. 대기시간은 선택한 계획의 총시간에 반영된다.

시간 우선은 주행·대기·충전시간의 합을 최소화한다. 충전비 우선에서 다익스트라와 표준 A\*는 예상 충전비를 최소화하고, 같은 비용이면 총시간이 짧은 계획을 선택한다. 충전비는 충전량에 충전기의 정격 출력 구간에 해당하는 한전 회원 안내가를 곱해 계산한다. 지도에서 표시할 기준을 바꿀 수 있고 결과 카드에는 두 기준의 총시간과 충전비가 함께 표시된다. [한전 회원 안내가](https://ev.or.kr/nportal/evcarInfo/initEvcarChargePriceV2.do)

**시드 10개 비교**를 누르면 현재 출발지·도착지와 배터리 조건에서 시드 1~10을 모두 실행한다. 공통 도로 경로 후보는 한 번만 계산하고 시드별 충전소 대기시간을 적용한다. 결과 표는 시드와 알고리즘마다 두 기준의 충전소, 충전량, 총 소요시간, 예상 충전비를 보여 준다. 도착까지 충전이 필요 없으면 충전 없음으로 표시하고, 후보에서 도달 가능한 경로가 없으면 경로 없음으로 표시한다.

표 위의 그래프와 요약은 시간 우선 계획의 총 소요시간과 충전비 우선 계획의 예상 충전비를 전환해 볼 수 있다. 평균은 해당 알고리즘에서 경로를 계산한 시드를 기준으로 한다. 최대 차이는 세 경로가 모두 계산된 각 시드에서 선택한 지표의 최댓값과 최솟값을 뺀 차이 중 가장 큰 값이다.

## 주행 중 대기시간 변화

경로 비교 뒤 **주행 중 대기시간 변화**에서 출발 계획을 고르고 **자동 주행 시작**을 누른다. 지도에서 차량이 도로 경로를 따라 빠르게 움직이고, 현재 잔량과 남은 시간, 예상 충전비가 표시된다. 주행을 일시정지하거나 같은 시드로 재생할 수 있다.

모의 출발 시각부터 2분마다 모든 충전소를 갱신한다. 독립 추첨 모형은 대기를 다시 뽑는다. 누적 모형은 같은 출발 대기에서 시작해 시간에 따라 남은 대기 업무를 소진하며, 각 2분 구간 경계에서 25% 확률로 3~12분의 새 업무를 더한다. 도착이 구간 사이에 있으면 이미 경과한 시간만큼 남은 대기를 줄인다. 두 모형은 관측자료에 맞춘 예측이 아니라 정책의 민감도를 평가하기 위한 시나리오다. 각 값은 시드, 충전소 ID, 경과 시간 구간으로 정해져 어느 경로를 달려도 같은 시드와 모의 시각에는 동일하다. 지도에는 대기시간 기준 시각과 대기가 있는 충전소를 표시한다. 경과 시간은 주행, 대기, 충전 단계에서 이어진다.

충전소로 이동 중에 대기가 갱신되면 현재 위치, 진행 방향, 추정 잔량과 최신 대기시간으로 다시 탐색한다. 기록에서 새 대기를 적용한 기존 계획과 재탐색 계획의 충전소, 남은 총시간, 충전비를 비교한다. 선택한 기준에서 더 유리한 계획으로 이어서 주행한다. 충전소에 도착하면 해당 차량은 진입 시점에 정해진 대기와 충전 계획을 진행한다. **직접 대기시간 바꾸기**에서도 재탐색을 시연할 수 있다. 재탐색에 쓰는 대기는 현재 모의 시각의 예상값이다.

**선택한 시드에서 끝까지 계산**은 시간 우선 차량 두 대를 목적지까지 시뮬레이션한다. 한 차량은 최초 계획을 지키고 한 차량은 충전소로 가는 동안 2분마다 현재 도로 진행 방향과 잔량에서 다시 탐색한다. 두 대 모두 충전소 도착 시점의 대기를 적용한다. 구간 안의 모의 위치와 잔량은 진행률로 보간한다. 화면에서 두 차량의 완주시간, 충전비와 충전소 변경 횟수를 확인할 수 있다.

[랜드마크 여정의 완주 결과](http://127.0.0.1:8765/#queue-study)는 서울역→고척스카이돔, 부산역→해운대역, 대전역→청주국제공항의 [60개 시드·모형별 쌍](experiments/queue-policy-finish.json)을 표시한다. 대기 모형별 30개 조건에서 재탐색이 더 빨랐던 경우는 독립 추첨 7개, 누적 대기열 4개였다. 초 단위 반올림 시 같은 경우는 각각 20개와 25개이고 더 늦었던 경우는 3개와 1개다. 같은 서버를 실행한 상태에서 프로젝트 루트의 다음 명령으로 세 여정의 결과를 다시 생성한다.

```powershell
node sites/ev-routing/run_queue_policy_benchmark.mjs http://127.0.0.1:8765
```

### 잔량을 고려하는 주행 중 재탐색과 도착 시 우회

지도 화면의 **주행 중 대기시간 변화 → 목적지까지 주행 정책 비교**에서 **도착 잔량과 대체 충전소를 고려하는 정책도 비교**를 켜고 **선택한 시드에서 끝까지 계산**을 누른다. 기존의 경로 유지·예상시간 우선 재탐색과 잔량 고려 정책을 같은 모의 시계에서 완주시킨다. 출발 전에도 정책별로 충전소 선택이 다를 수 있다. 지도 위 자동차 애니메이션은 기존 정책을 유지한다.

* 새 정책은 찾은 도로 후보 중 직행이 가능하면 직행하고, 충전이 필요하면 예상 도착 잔량을 확인한다. 우선순위는 **목표에서 충전하지 않고 다른 공용 충전소까지 5%를 남기고 갈 수 있는 곳**, **목표 도착 잔량만 5% 이상인 곳**, **그 밖의 도달 가능한 곳** 순이다. 마지막 경우에는 출발 시 도착 여유가 가장 큰 곳을 택하고 경고한다. 검색한 범위 안에 대안이 확인되지 않으면 대기시간이 짧아 보인다는 이유만으로 미확인 충전소로 옮기지 않는다.
* 주행 중에는 모의 시간 2분마다 최신 대기를 확인한다. 같은 수준의 대안이 확보된 두 충전소 사이를 바꿀 때는 예상 도착이 최소 3분 빨라져야 한다. 더 높은 수준의 대안을 확보하기 위한 변경은 시간이 늘더라도 허용한다.
* 도착해 **줄을 서기 직전**, 현재 줄에서 충전해 목적지로 가는 방안과 예비 충전소로 이동해 충전한 뒤 목적지까지 가는 방안을 다시 비교한다. 두 구간의 통행 방향과 잔량을 확인하고, 현재 대기를 기준으로 목적지 도착이 3분 이상 빨라질 때만 한 번 우회한다. 예비 충전소에서 실제로 겪을 모의 대기는 그곳에 도착한 시각의 값이다. 줄에 들어간 후에는 대기를 확정하고 다시 나가지 않는다.
* 예비 충전소는 목표 지점의 실제 지도상 진입 방향에서 출발해 서로 다른 한전 공용 지점에 도달하는 도로를 찾는 방식으로 확인한다. 직선 20km 이내 가까운 6곳까지, 후보당 7,500개 상태까지 조사하므로 **미확인**은 불가능하다는 증명이 아니다. 주차장 진출입 간격은 에너지 여유에 포함하고, 우회 계획의 미매핑 연결부 통행시간은 10km/h로 근사한다. 줄에서 정차 중 공조 전력, 실제 현장 개방·고장·점유 여부는 모델링하지 않는다. 5%와 3분은 실험 설정이다.

기존 서버를 실행한 뒤 다음 두 명령으로 비교를 재현한다.

```powershell
node sites/ev-routing/run_guarded_queue_benchmark.mjs
node sites/ev-routing/run_arrival_queue_shock.mjs
```

[기존 시드 60조건의 완주 기록](experiments/queue-policy-guarded.json)과 [서울관 도착 시 대기 급증 통제 실험](experiments/queue-arrival-shock.json)은 분리해 보관한다.

## 탐색 시연

[탐색 시연](http://127.0.0.1:8765/#search-demo)의 **도로망 탐색**은 다익스트라, 표준 A*, Greedy Best-First, 증분 충전 A*를 가상 도로망에서 실행한 기록을 보여 준다. **탐색 과정**을 재생하면 검토한 도로, 주행시간, 충전과 잔량 변화, 후보의 우선순위 점수가 표시된다. **최종 주행 경로**를 누르면 선택한 도로만 강조되며, 출발과 도착 사이의 주행과 충전이 순서대로 표시된다.

**충전 계산 비교**는 같은 충전소에서 표준 A*가 충전량과 도로를 짝지어 검토하고 증분 충전 A*가 한 충전 상태를 여러 도로에 사용하는 예시다. **증분 충전 A* 탐색 보기**를 누르면 급속 충전 5분 대기 조건의 첫 충전 단계가 열린다. **다음 충전 후보**에서 같은 충전 방문의 다음 잔량을 확인할 수 있다.

**후보 선택 예시**에서는 가상 후보 세 곳 중 어느 곳을 먼저 검토할지 알고리즘마다 비교한다. **전체 탐색 기록**의 단계 버튼을 눌러 실제 시연에서 검토한 위치와 잔량으로 이동할 수 있다.

## 복수 충전 최적화 실험

실험용 최적화기는 레이 EV의 위치와 배터리 잔량을 상태로 탐색해 충전소 순서와 충전량을 함께 고른다. 잔량은 1% 단위로 표현하고 주행·대기·충전시간의 합을 최소화한다. 도착 잔량은 5% 이상이어야 한다. 예제는 대전시청에서 부산시청까지 준비한 OSM 주행 구간 8개와 충전소 4곳을 사용한다.

저장소 루트에서 다음 명령으로 시드 4의 결과를 재현할 수 있다. `--seed 4`를 생략하면 예제의 대기는 모두 0분이고, `--max-stops 1`을 더하면 충전 1회 제한을 적용한다.

```powershell
python sites/ev-routing/multi_stop_optimizer.py sites/ev-routing/experiments/ray-multi-stop-daejeon-busan.json --seed 4
```

대규모 비교는 기존 12개 여정의 잔량 8·13·25·45%와 11개 도시를 연결한 110개 방향별 여정의 잔량 13%를 사용한다. 각 조건에서 대기 0분과 시드 1~10에 대해, 같은 OSM 후보 그래프의 충전 1회 이하 계획과 복수 충전 계획을 구한다. [기존 여정 후보](experiments/multistop-existing-networks.json) · [권역 연결 후보](experiments/multistop-regional-network.json) · [시드별 결과](experiments/multistop-benchmark-results.json)

```powershell
python sites/ev-routing/run_multi_stop_benchmark.py sites/ev-routing/experiments/multistop-existing-networks.json sites/ev-routing/experiments/multistop-regional-network.json --output sites/ev-routing/experiments/multistop-benchmark-reproduced.json
```

세 알고리즘의 복수 충전 비교는 모든 방식에서 충전 횟수의 상한을 풀고 같은 잔량 상태와 대기 조건을 사용한다. 표준 A*와 Greedy Best-First는 최소 주행시간과 최소 충전시간을 합한 남은 시간의 하한을 사용한다. 다익스트라와 A*는 총시간이 정확히 같을 때 충전 횟수가 적은 계획을 우선한다. [최초 실험 결과](experiments/multistop-algorithm-comparison.json) · [재실험 결과](experiments/multistop-stop-tiebreak-comparison.json) · [보고서](REPORT.md#총시간이-같은-경우-충전-횟수-우선)

```powershell
python sites/ev-routing/run_multi_stop_algorithm_comparison.py sites/ev-routing/experiments/multistop-existing-networks.json sites/ev-routing/experiments/multistop-regional-network.json --output sites/ev-routing/experiments/multistop-stop-tiebreak-comparison-reproduced.json
```

복수 충전 비용 실험은 보관한 한전 충전기별 정격 출력에 회원 안내 단가를 적용한다. 대기는 같은 충전소 안에서도 충전기별로 설정된다. 같은 조건에서 최단시간, 최저 충전비, 최단시간보다 5분 이내로 늦는 최저 충전비 계획을 비교한다. 원시 결과에는 충전기별 출력·단가·충전량과 시드별 비교가 포함된다. [비교 결과](experiments/multistop-time-price-comparison.json) · [보고서](REPORT.md#총-소요시간과-예상-충전비-비교)

```powershell
python sites/ev-routing/run_charging_tradeoff_comparison.py sites/ev-routing/experiments/multistop-existing-networks.json sites/ev-routing/experiments/multistop-regional-network.json --output sites/ev-routing/experiments/multistop-time-price-comparison-reproduced.json
```

## 확보한 데이터

파일 경로는 저장소 루트 기준이다. 원본과 결합 파일은 로컬 `data/ev/`에 있다.

| 파일 | 내용 |
| --- | --- |
| `data/ev/raw/osm/south-korea-261128.osm.pbf` | 2026년 11월 29일 06:20 KST 기준 대한민국 OSM 원본. [Geofabrik 대한민국 추출본](https://download.geofabrik.de/asia/south-korea/) |
| `data/ev/raw/chargers/kepco-stations-20251231.csv` | 한전 운영 충전소 좌표와 주소. [한전 위경도 자료](https://www.data.go.kr/data/15102458/fileData.do) |
| `data/ev/raw/chargers/kepco-charger-capacity-20240603.csv` | 한전 운영 충전기의 정격 출력(kW). [한전 충전기 용량 자료](https://www.data.go.kr/data/15039557/fileData.do) |
| `data/ev/processed/kepco-chargers-with-coordinates.csv` | 충전소 ID로 좌표와 출력을 결합한 충전기 10,123기, 충전소 4,492곳. |
| `data/ev/raw/chargers/kepco-charger-codes-20230531.csv` | 한전 충전기별 용도 분류. 충전소 ID와 충전기 ID가 모두 일치하는 기록을 사용한다. [한전 충전기 코드 자료](https://www.data.go.kr/data/15114166/fileData.do) |

## 전처리 실행

저장소 루트에서 실행한다. `build_graph.py`는 기본 그래프 파일이 이미 있으면 중단한다. 다른 파일을 생성하려면 `--output`을 지정한다.

```powershell
python -m venv sites/ev-routing/.venv
& 'sites/ev-routing/.venv/Scripts/python.exe' -m pip install -r 'sites/ev-routing/requirements.txt'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/build_graph.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/prepare_station_usage.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/match_chargers.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/extract_places.py'
```

## 결과 파일

- `data/ev/processed/road-graph.sqlite`는 OSM 노드 ID와 도로의 물리 구간을 보존한다. `directed_edges`에는 통행 방향, 길이, 제한속도 또는 도로 유형별 기본 속도, 추정 주행시간이 있다. 사유도로와 차량 통행이 차단된 구간은 기본 그래프에서 제외한다. 목적지·고객 제한과 조건부 태그는 간선에 남긴다.
- `data/ev/processed/kepco-station-usage.csv`는 2023년 한전 분류 스냅샷을 이용한 충전소별 통행·이용 검토 자료다. 결합 입력의 충전기 전부가 원본에서 `공용`으로 확인된 충전소를 `공용`으로 표시한다. 분류가 섞여 있거나 일부가 빠진 기록은 별도로 표시한다.
- `data/ev/processed/station-connections.csv`는 충전소당 한 행이다. `segment_id`와 `u`, `v`는 그래프의 구간을 가리키고, `fraction`은 `u`에서 `v` 방향으로 측정한 구간 내 위치다. `enter_from_u/v`와 `exit_to_u/v`로 도로의 어느 끝에서 진입하고 출차할 수 있는지 판정한다. `allow_turnaround`는 주차장·진입로에서 같은 쪽으로 출차 가능한 경우에만 켜진다. 같은 충전소의 충전기들은 `station_id`로 이 연결을 공유한다.
- `data/ev/processed/station-connection-candidates.csv`에는 주변 후보 도로와 판정 근거가 있다. 주행 경로에는 `matched` 연결만 사용하고, `review`와 `unmatched`는 보완 대상에 둔다.
- `data/ev/processed/osm-places.csv`는 OSM 원본에서 추출한 로컬 장소 검색 목록이다.

연결 검사에서는 진입과 출차 각각 600m 이내에 간선도로에 닿거나, 서로 다른 공용 OSM 도로 두 개를 포함해 공용 도로를 합계 60m 이상 통과할 수 있어야 한다. 이 검사에는 단일 교차점에 적용되는 기본 회전 제한을 반영한다. 여러 도로 구간을 경유하는 회전 제한과 시간대별 통행 규칙은 `way_conditions`, `turn_restrictions`, `restriction_members`에 보존하며 경로 계산에서 적용해야 한다. 점유 상태와 대기시간은 경로 비교 시나리오에서 입력한다.

## 전국 스냅샷 결과

자동차 그래프에는 노드 9,523,275개와 방향 간선 18,826,175개가 있다. 한전 충전소 4,492곳에 대해 연결을 검사했다.

| 판정 | 충전소 | 충전기 |
| --- | ---: | ---: |
| `matched` | 476 | 762 |
| `review` | 3,958 | 9,194 |
| `unmatched` | 58 | 167 |

17개 시도에 자동 연결이 있다. `matched` 중 4곳은 OSM 충전소 POI를 이용했고, 472곳은 OSM에 기록된 진입로 형상과 방향 경로에서 추정했다. 섬진강휴게소 순천방향과 부산방향은 서로 다른 진입·출차 도로에 연결했다.
### 랜드마크 복수 충전 실험

로컬 서버에서 [랜드마크 실험 화면](http://127.0.0.1:8765/landmarks.html)을 연다. 전주역 → 목포역, 부산역 → 강릉역 등 두 권역의 12개 방향별 여정에서 출발 잔량, 충전소 도착 여유(0% 또는 5%), 잔량 계산 단위(1 또는 0.5%포인트), 충전 곡선, 대기 시드를 바꿀 수 있다. 버튼을 누르면 네 탐색기가 같은 후보 도로에서 새로 계산한 충전소와 충전량을 표시한다. 기본 예시는 전주역 → 목포역, 25%, 시드 4다.

기준 모델과 구분해 시험하는 감속 모델의 차량 출력 상한은 잔량 80%까지 37 kW, 80~90%에서 25 kW, 90% 이후 15 kW다. 레이의 실측 곡선으로 보정한 값이 아니다. 충전소 출력을 함께 적용하고, 중간 잔량 여유는 실제로 충전을 시작하는 방문에서 확인한다. 도로 선택지와 차량 제약, 모의 대기, 데이터 범위에 관한 검증 결과는 [프로젝트 보고서](REPORT.md#랜드마크-재검증)에서 확인할 수 있다.

저장소 루트에서 아래 명령으로 동일한 후보망을 다시 평가할 수 있다. 첫 명령은 2,376개 정확성 비교와 396개 조건별 반복 시간 측정을 수행하고, 새 실행 파일에 결과를 쓴다. 두 번째 명령은 충전이 한 번 필요한 경우에 가까운 충전소와 최소시간 충전소가 일치하는 횟수를 집계한다.

```powershell
python sites/ev-routing/run_battery_sensitivity.py --suite landmarks --output sites/ev-routing/experiments/landmark-recheck.json
python sites/ev-routing/run_landmark_nearest.py
```

## 독립 권역의 랜드마크 도로 실험

대전역·전주역·광주송정역·목포역을 포함하는 서남권과 부산역·포항역·동해역·강릉역을 포함하는 동해안에 독립된 후보망을 준비했다. 각 사각 영역에서 양 끝이 내부에 있는 통행 가능한 OSM 도로 구간을 추출하고, 단방향 통행과 단일 교차점 회전 제한을 적용했다. 충전소는 한전의 매칭 결과 중 진입·출차·주차장 내 회차를 허용하는 21곳을 선정했다. 실제 개방 여부와 통행시간은 현장 확인하지 않았다.

각 방향별 출발지·도착지·충전소 조합에서 최소 주행시간, 최소 거리, 두 가지 시간·거리 합산 기준으로 계산했다. 이 네 탐색으로 발견한 경로 중 시간이 더 들고 거리도 더 긴 경로를 제거했다. 네 기준으로 드러나지 않는 절충 경로 또는 권역 경계를 넘어가는 경로는 실험 대상에서 제외된다. 별도로 지도 화면의 배터리 제한 도로 탐색은 같은 방향 진입 상태에서도 더 빠른 경로와 거리가 더 짧은 경로를 각각 보존하며, 기존 탐색 예산은 확장한 상태마다 차감한다.

아래 명령은 저장소 루트에서 실행한다. 충전소 승하차 지점의 좌표는 기존 매칭 파일에서 읽으며, 도로망 준비 후 두 질의 방식의 비교를 재현할 수 있다.

```powershell
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/build_landmark_networks.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/run_landmark_road_comparison.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/test_road_battery_frontier.py'
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/export_landmark_example.py'
```

[랜드마크 후보망](experiments/multistop-landmark-networks.json)과 [최소시간 도로 대비 시간·에너지 대안 결과](experiments/landmark-road-alternatives-comparison.json)에 범위와 개별 시나리오가 저장된다. [부산역–불국사주차장 GeoJSON](experiments/busan-bulguksa-road-traces.geojson)은 OSM 도로의 실제 경로를 담고 있다. 지도 그림 출력은 Matplotlib이 설치된 환경에서 마지막 명령에 `--reuse-geometry --png 출력경로.png`를 추가한다.

### 0.1%포인트까지 세분화한 배터리 실험

증분 충전 A*로 서남권·동해안의 같은 396조건을 1, 0.5, 0.1%포인트에서 비교한다. 출발 잔량(13·25·45%), 충전소 도착 여유(5%), 고잔량 충전 감속, 도로 후보와 대기는 고정한다. 레이 EV 35.2kWh에서 한 칸은 각각 0.352, 0.176, 0.0352kWh다. 각 주행 구간에서 소비량을 해당 단위로 올림하므로 충전량과 주행 가능 여부 모두에 영향을 줄 수 있다.

```powershell
& 'sites/ev-routing/.venv/Scripts/python.exe' 'sites/ev-routing/run_tenth_grid_benchmark.py'
```

[조건별 충전 계획과 실행시간](experiments/landmark-tenth-grid-comparison.json)에 세 단위의 결과를 함께 저장한다. 기본 경로 엔진은 1%포인트를 유지하며, 단일 CLI 질의에는 `--soc-step 0.1 --algorithm incremental-astar`를 지정할 수 있다. 랜드마크 웹 화면의 선택지는 1과 0.5%포인트다.

### 충전소 연결 근거를 바꾼 검증

저장소 루트에서 `sites/ev-routing/.venv/Scripts/python.exe sites/ev-routing/audit_station_access.py`를 실행하면 [전국 진입 근거 감사와 여정 민감도](experiments/station-access-audit.json)를 재현한다. 4,492곳에서 자동 연결 476곳, 검토 대기 3,958곳, 미연결 58곳을 시도·용도·사유별로 집계했다. 검토 대기 중 한전 공용 코드와 대응 OSM 충전 지점이 함께 있는 17곳을 대상으로, 전국 OSM 단순 폐곡선 주차장 46,929개를 대조했다. 충전 지점 7개가 주차장 안에 있었고, 공용 통행 명시·한전 좌표의 동일 주차장 포함·35m 이내 방향 통행 가능한 진입로가 함께 확인된 곳은 0개였다. 관계형 주차장 영역과 현장 개방 여부는 검사 범위에 포함하지 않았다.

시간·거리 대안이 있는 두 권역의 396개 조건에서 연결 근거만 바꾸었다. 모든 자동 연결을 허용하면 396개, 한전 공용 용도 코드까지 요구해도 396개가 완주했다. 공용 코드와 함께 OSM 충전 POI 연결 또는 추정 진입로까지 거리 10m 이하를 요구하면 341개였다. 공용 코드와 OSM 충전 POI 연결만 허용하면 실험 후보 21곳 중 1곳이 남아 11개가 완주했다. 이는 어떤 연결을 인정하는지에 대한 민감도이며, 실제 시설 폐쇄율과 차이가 있다.
