const energyFormat = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 3 });

function journeyRow(kind, action, title, details) {
  const item = document.createElement('li');
  item.className = 'search-demo-journey-row';
  item.dataset.kind = kind;
  const heading = document.createElement('div');
  heading.className = 'search-demo-journey-row-heading';
  const label = document.createElement('span');
  label.className = 'search-demo-journey-action';
  label.textContent = action;
  if (action !== title) heading.append(label);
  const location = document.createElement('strong');
  location.textContent = title;
  heading.append(location);
  const caption = document.createElement('p');
  caption.append(...details.map((detail) => {
    const value = document.createElement('span');
    value.textContent = detail;
    return value;
  }));
  item.append(heading, caption);
  return item;
}

export function renderJourney(root, scenario, algorithm, timeLabel) {
  root.classList.add('search-demo-journey');
  const title = document.createElement('h2');
  title.id = 'search-demo-journey-title';
  title.textContent = '최종 주행 경로';
  root.setAttribute('aria-labelledby', title.id);
  const header = document.createElement('div');
  header.className = 'panel-heading';
  header.append(title);
  const summary = document.createElement('p');
  summary.className = 'search-demo-journey-summary';
  root.replaceChildren(header, summary);

  if (!algorithm.available) {
    summary.classList.add('search-demo-journey-unavailable');
    summary.textContent = '이 조건에서 도착할 수 있는 경로를 찾지 못했습니다.';
    return;
  }

  summary.textContent = `총 ${timeLabel(algorithm.totalSeconds)} · 충전 ${algorithm.chargingStops}회`;
  const labels = new Map(scenario.nodes.map(({ id, label }) => [id, label]));
  const timeline = document.createElement('ol');
  timeline.className = 'search-demo-journey-timeline';
  timeline.setAttribute('role', 'list');
  timeline.append(journeyRow('start', '출발', labels.get(scenario.origin), [`잔량 ${scenario.initialSocPercent}%`]));

  for (const step of algorithm.steps) {
    const { from, to, charge, startSocPercent, departureSocPercent, arrivalSocPercent, driveSeconds } = step;
    if (charge) {
      const energy = energyFormat.format(charge.energyKwh);
      timeline.append(journeyRow('charge', '충전', charge.name, [
        `잔량 ${startSocPercent}% → ${departureSocPercent}%`, `${energy} kWh`,
        `대기 ${timeLabel(charge.waitSeconds)}`, `충전 ${timeLabel(charge.chargeSeconds)}`,
      ]));
    }
    const action = to === scenario.destination ? '도착' : '주행';
    timeline.append(journeyRow('drive', action, `${labels.get(from)} → ${labels.get(to)}`, [
      `주행 ${timeLabel(driveSeconds)}`, `잔량 ${departureSocPercent}% → ${arrivalSocPercent}%`,
    ]));
  }

  root.append(timeline);
}
