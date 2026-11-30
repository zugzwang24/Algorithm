const candidates = [
  { name: '출발지 쪽 교차로', elapsed: 15, remaining: 45 },
  { name: '중간 충전소', elapsed: 25, remaining: 20 },
  { name: '목적지 근처 교차로', elapsed: 45, remaining: 10 },
];

const astarRule = {
  criterion: '지금까지와 앞으로의 합',
  score: ({ elapsed, remaining }) => elapsed + remaining,
  calculation: ({ elapsed, remaining }) => `${elapsed}분 + ${remaining}분 = ${elapsed + remaining}분`,
  formula: 'g + h',
  reason: '지금까지 걸린 시간과 앞으로의 예상 시간을 더한 값이 가장 작아요.',
};

const rules = {
  dijkstra: {
    criterion: '지금까지 걸린 시간',
    score: ({ elapsed }) => elapsed,
    calculation: ({ elapsed }) => `${elapsed}분`,
    formula: 'g',
    reason: '세 후보 중 여기까지 오는 데 걸린 시간이 가장 짧아요.',
  },
  astar: astarRule,
  greedy: {
    criterion: '앞으로 걸릴 시간 추정치',
    score: ({ remaining }) => remaining,
    calculation: ({ remaining }) => `${remaining}분`,
    formula: 'h',
    reason: '세 후보 중 목적지까지 남은 예상 시간이 가장 짧아요.',
  },
  'incremental-astar': { ...astarRule, reason: '두 A*는 같은 합으로 다음 후보를 골라요.' },
};

export function initPriorityGuide(root, openChargeGuide) {
  root.innerHTML = `
    <section class="panel priority-guide" aria-labelledby="priority-guide-title">
      <div class="priority-guide-heading">
        <h2 id="priority-guide-title">세 후보 중 어디를 먼저 볼까?</h2>
        <p>경로를 찾는 도중 가상 후보 세 곳이 남았다고 가정합니다. 표시된 시간으로 다음에 검토할 후보 한 곳을 고르는 예시입니다.</p>
      </div>
      <div class="priority-guide-controls" role="group" aria-label="탐색 방법 선택">
        <button type="button" data-guide-algorithm="dijkstra" aria-pressed="true" aria-controls="priority-guide-result">다익스트라</button>
        <button type="button" data-guide-algorithm="astar" aria-pressed="false" aria-controls="priority-guide-result">표준 A*</button>
        <button type="button" data-guide-algorithm="greedy" aria-pressed="false" aria-controls="priority-guide-result">Greedy Best-First</button>
        <button type="button" data-guide-algorithm="incremental-astar" aria-pressed="false" aria-controls="priority-guide-result">증분 충전 A*</button>
      </div>
      <div class="priority-guide-grid" data-guide-criterion="dijkstra">
        <div class="priority-guide-options">
          <div class="priority-guide-key"><span>설명용 후보</span><span data-guide-score-heading>지금까지 걸린 시간</span></div>
          <ul class="priority-guide-candidates" aria-label="다음 탐색 후보"></ul>
        </div>
        <div class="priority-guide-result" id="priority-guide-result">
          <div role="status" aria-atomic="true">
            <p class="priority-guide-result-label">다음에 검토할 후보</p>
            <h3 data-guide-winner></h3>
            <p class="priority-guide-math" data-guide-math></p>
            <p class="priority-guide-why" data-guide-why></p>
          </div>
          <button class="secondary-button priority-guide-open-charge" type="button" aria-controls="search-demo-charge" hidden>충전 계산 차이 보기</button>
        </div>
      </div>
    </section>`;

  const section = root.firstElementChild;
  const list = section.querySelector('.priority-guide-candidates');
  const grid = section.querySelector('.priority-guide-grid');
  const buttons = [...section.querySelectorAll('[data-guide-algorithm]')];
  const chargeButton = section.querySelector('.priority-guide-open-charge');
  const maxTime = Math.max(...candidates.map(({ elapsed, remaining }) => elapsed + remaining));
  const rows = candidates.map((candidate) => {
    const { name, elapsed, remaining } = candidate;
    const row = document.createElement('li');
    row.className = 'priority-guide-row';
    row.innerHTML = `
      <div class="priority-guide-route">
        <strong>${name}</strong>
        <div class="priority-guide-bar" aria-hidden="true">
          <span class="priority-guide-elapsed" style="width:${elapsed / maxTime * 100}%"></span>
          <span class="priority-guide-remaining" style="width:${remaining / maxTime * 100}%"></span>
        </div>
        <div class="priority-guide-times">
          <span class="priority-guide-time-elapsed">지금까지 <b>${elapsed}분</b></span>
          <span class="priority-guide-time-remaining">앞으로 추정 <b>${remaining}분</b></span>
        </div>
      </div>
      <div class="priority-guide-score"><strong></strong><span>다음 후보</span></div>`;
    list.append(row);
    return { row, candidate, score: row.querySelector('.priority-guide-score strong') };
  });

  function choose(key) {
    const rule = rules[key];
    const winner = candidates.reduce((best, current) => rule.score(current) < rule.score(best) ? current : best);
    grid.dataset.guideCriterion = key;
    for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.guideAlgorithm === key));
    for (const { row, candidate, score } of rows) {
      if (candidate === winner) row.setAttribute('aria-current', 'true');
      else row.removeAttribute('aria-current');
      score.textContent = `${rule.score(candidate)}분`;
    }
    section.querySelector('[data-guide-score-heading]').textContent = `${rule.criterion} (${rule.formula})`;
    section.querySelector('[data-guide-winner]').textContent = winner.name;
    section.querySelector('[data-guide-math]').textContent = rule.calculation(winner);
    section.querySelector('[data-guide-why]').textContent = rule.reason;
    chargeButton.hidden = key !== 'incremental-astar';
  }

  for (const button of buttons) button.addEventListener('click', () => choose(button.dataset.guideAlgorithm));
  chargeButton.addEventListener('click', openChargeGuide);
  choose('dijkstra');
}
