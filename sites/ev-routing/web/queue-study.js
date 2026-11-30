const select = document.getElementById('queue-study-trip');
const model = document.getElementById('queue-study-model');
const summary = document.getElementById('queue-study-summary');
const rows = document.getElementById('queue-study-rows');
const formatWon = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });

function duration(value) {
  const seconds = Math.round(Math.abs(value));
  return `${Math.floor(seconds / 60)}분 ${seconds % 60}초`;
}
function cell(value, detail) {
  const td = document.createElement('td');
  td.textContent = value;
  if (detail) {
    const note = document.createElement('small');
    note.textContent = detail;
    td.append(note);
  }
  return td;
}

async function load() {
  const response = await fetch('/api/queue/study');
  if (!response.ok) throw new Error('완주 결과를 불러올 수 없습니다.');
  const { journeys } = await response.json();
  for (const { id, trip } of journeys) {
    const option = document.createElement('option');
    option.value = id;
    option.textContent = `${trip.origin.label} → ${trip.destination.label} · 출발 ${trip.socPercent}%`;
    select.append(option);
  }
  function render() {
    const runs = journeys.find(trip => trip.id === select.value).runs.filter(row => row.model === model.value);
    const finished = runs.filter(row => row.available);
    const wins = finished.filter(row => Math.round(row.savedSeconds) > 0).length;
    const losses = finished.filter(row => Math.round(row.savedSeconds) < 0).length;
    const mean = finished.length ? finished.reduce((sum,row) => sum + row.savedSeconds, 0) / finished.length : 0;
    summary.textContent = `${runs.length}개 시드 · ${finished.length}쌍 완주 · 재탐색이 빠름 ${wins} / 같은 시간 ${finished.length-wins-losses} / 느림 ${losses} · 평균 ${duration(mean)} ${mean < 0 ? '늦게' : '단축'}`;
    rows.replaceChildren();
    for (const run of runs) {
      const tr = document.createElement('tr');
      const seed = document.createElement('th');
      seed.scope = 'row';
      seed.textContent = String(run.seed).padStart(2,'0');
      tr.append(seed);
      if (!run.available) {
        const result = cell('초기 계획 없음');
        result.colSpan = 5;
        tr.append(result);
      } else {
        const dt = run.savedSeconds, dc = run.savedWon;
        tr.append(cell(duration(run.hold.totalSeconds),run.hold.station ?? '직행'),
          cell(duration(run.replan.totalSeconds),run.replan.station ?? '직행'),
          cell(Math.round(dt) === 0 ? '같음' : `${duration(dt)} ${dt > 0 ? '단축' : '지연'}`),
          cell(Math.abs(dc) < .005 ? '같음' : `${formatWon.format(Math.abs(dc))}원 ${dc > 0 ? '절감' : '증가'}`),
          cell(`${run.replan.diversions}회`));
      }
      rows.append(tr);
    }
  }
  render();
  select.addEventListener('change', render);
  model.addEventListener('change', render);
}
load().catch(error => { summary.textContent = error.message; });
