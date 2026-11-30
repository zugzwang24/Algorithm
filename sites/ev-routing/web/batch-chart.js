const series = [
  { key: 'dijkstra', label: '다익스트라' },
  { key: 'astar', label: '표준 A*' },
  { key: 'greedy', label: 'Greedy Best-First' },
];

const tickSteps = [1, 2, 5, 10, 15, 30, 60, 120, 180, 300, 600, 900, 1200, 1800, 2700, 3600, 7200];
const costTickSteps = [100, 200, 500, 1_000, 2_000, 5_000, 10_000, 20_000, 50_000];
const won = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function valueFor(result, key, field) {
  const route = result.algorithms.find((option) => option.key === key);
  const value = route?.[field];
  return route?.available && Number.isFinite(value) && value >= 0 ? value : null;
}

export function renderBatchChart(container, results, formatTime, objective = 'time') {
  if (!results.length) {
    container.replaceChildren();
    return;
  }

  const isCost = objective === 'cost';
  const field = isCost ? 'totalCostWon' : 'totalSeconds';
  const label = isCost ? '예상 충전비' : '총 소요시간';
  const missing = isCost ? '충전비 미확인 또는 경로 없음' : '경로 없음';
  const seeds = results.map((result) => ({
    label: String(result.seed).padStart(2, '0'),
    values: series.map(({ key }) => valueFor(result, key, field)),
  }));
  const maximum = Math.max(0, ...seeds.flatMap(({ values }) => values));
  const rounding = isCost ? 10_000 : 3600;
  const steps = isCost ? costTickSteps : tickSteps;
  const step = steps.find((candidate) => candidate >= maximum / 3) ?? Math.ceil(maximum / (3 * rounding)) * rounding;
  const intervals = Math.max(1, Math.ceil(maximum / step));
  const scale = step * intervals;
  const axisUnit = isCost ? '원' : step >= 60 ? '분' : '초';

  const chart = element('figure', 'panel seed-chart');
  chart.dataset.objective = objective;
  const heading = element('figcaption', 'seed-chart__heading');
  heading.append(element('h3', 'seed-chart__title', `시드별 ${label}`));
  const legend = element('ul', 'seed-chart__legend');
  for (const { key, label } of series) {
    const entry = element('li', 'seed-chart__legend-entry');
    const swatch = element('i', `seed-chart__swatch seed-chart__color--${key}`);
    swatch.setAttribute('aria-hidden', 'true');
    entry.append(swatch, label);
    legend.append(entry);
  }
  heading.append(legend);
  chart.append(heading);

  const plot = element('div', 'seed-chart__plot');
  const ticks = element('div', 'seed-chart__ticks');
  const guide = element('div', 'seed-chart__guide');
  ticks.setAttribute('aria-hidden', 'true');
  guide.setAttribute('aria-hidden', 'true');
  for (let mark = 0; mark <= intervals; mark++) {
    const value = (intervals - mark) * step;
    const position = `${(mark / intervals) * 100}%`;
    const tickValue = axisUnit === '분' ? value / 60 : isCost ? won.format(value) : value;
    const tick = element('span', 'seed-chart__tick', `${tickValue}${axisUnit}`);
    tick.style.top = position;
    ticks.append(tick);
    const line = element('span', 'seed-chart__line');
    line.style.top = position;
    guide.append(line);
  }

  const groups = element('ol', 'seed-chart__groups');
  groups.setAttribute('aria-label', `시드별 알고리즘 ${label}`);
  groups.style.setProperty('--seed-chart-count', seeds.length);
  for (const { label: seed, values } of seeds) {
    const group = element('li', 'seed-chart__group');
    group.tabIndex = 0;
    const bars = element('div', 'seed-chart__bars');
    bars.setAttribute('aria-hidden', 'true');
    const tooltip = element('div', 'seed-chart__tooltip');
    tooltip.setAttribute('aria-hidden', 'true');
    const summaries = [];
    for (const [index, { key, label: algorithm }] of series.entries()) {
      const value = values[index];
      const formatted = value === null ? missing : isCost ? `${won.format(value)}원` : formatTime(value);
      summaries.push(`${algorithm} ${formatted}`);
      const bar = element('span', `seed-chart__bar seed-chart__color--${key}`);
      if (value === null) {
        bar.classList.add('seed-chart__bar--missing');
        bar.textContent = '–';
      } else {
        bar.style.height = `${(value / scale) * 100}%`;
      }
      bars.append(bar);
      const detail = element('div', 'seed-chart__tooltip-row');
      detail.append(element('span', '', algorithm), element('b', '', formatted));
      tooltip.append(detail);
    }
    group.setAttribute('aria-label', `시드 ${seed}, ${summaries.join(', ')}`);
    const seedLabel = element('span', 'seed-chart__seed', seed);
    seedLabel.setAttribute('aria-hidden', 'true');
    group.append(bars, seedLabel, tooltip);
    groups.append(group);
  }

  plot.append(ticks, guide, groups);
  chart.append(plot);
  if (seeds.some(({ values }) => values.includes(null))) {
    chart.append(element('p', 'seed-chart__missing-note', `– ${missing}`));
  }
  container.replaceChildren(chart);
}
