const steps = [
  {
    label: '20% 그대로', bundled: '20% 그대로 출발', transition: '20% 그대로 출발', detail: '충전 없이 출발',
    status: '충전하지 않으면 두 방식 모두 20%에서 도로 A와 B를 각각 확인합니다.',
  },
  {
    label: '21%까지', bundled: '20% → 21% 충전', transition: '20% → 21% 충전', detail: '첫 충전 · 대기 1회',
    status: '증분 충전 A*는 21% 상태를 두 도로에서 함께 씁니다. 두 방식 모두 A와 B의 주행 가능 여부를 각각 확인합니다.',
  },
  {
    label: '22%까지', bundled: '20% → 22% 충전', transition: '21% → 22% 충전', detail: '같은 방문 · 추가 대기 없음',
    status: '증분 충전 A*는 21%에서 1%p를 더해 22% 상태를 만듭니다. 충전소 대기시간은 첫 충전에 한 번만 붙습니다.',
  },
];
const roads = ['도로 A', '도로 B'];

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function heading(title, description) {
  const header = element('header', 'charge-guide-card-heading');
  header.append(element('h3', '', title), element('p', '', description));
  return header;
}

export function initChargeGuide(root, openTrace) {
  const panel = element('section', 'panel charge-guide');
  panel.setAttribute('aria-label', '두 A*의 충전 탐색 시연');
  const title = element('h2', '', '두 A*는 충전을 어떻게 다르게 계산할까?');
  const intro = element('p', 'charge-guide-intro', '가상 예시 · 충전소에 잔량 20%로 도착했습니다. 출발할 수 있는 도로는 A와 B입니다.');
  const controls = element('div', 'charge-guide-controls');
  controls.setAttribute('role', 'group');
  controls.setAttribute('aria-label', '예시 단계 선택');
  const status = element('p', 'charge-guide-status');
  status.setAttribute('role', 'status');

  const cards = element('div', 'charge-guide-cards');
  const bundled = element('article', 'charge-guide-card charge-guide-bundled');
  const pairs = element('ul', 'charge-guide-pairs');
  pairs.setAttribute('role', 'list');
  bundled.append(heading('기존 A*', '충전과 주행을 도로마다 한 후보로 묶습니다.'), pairs);

  const incremental = element('article', 'charge-guide-card charge-guide-incremental');
  const chain = element('ol', 'charge-guide-chain');
  chain.setAttribute('role', 'list');
  chain.setAttribute('aria-label', '충전 상태 순서');
  const options = element('ul', 'charge-guide-options');
  options.setAttribute('role', 'list');
  options.setAttribute('aria-label', '같은 충전 상태에서 확인할 도로');
  options.append(...roads.map((road) => element('li', 'charge-guide-road', road)));
  const fork = element('div', 'charge-guide-fork');
  fork.setAttribute('aria-hidden', 'true');
  incremental.append(heading('증분 충전 A*', '충전 상태 하나에서 두 도로로 나뉩니다.'), chain, fork, options);
  cards.append(bundled, incremental);

  function showStep(index) {
    const step = steps[index];
    for (const [position, button] of buttons.entries()) {
      button.setAttribute('aria-pressed', String(position === index));
    }
    pairs.replaceChildren(...roads.map((road) => {
      const item = element('li', 'charge-guide-pair');
      const arrow = element('span', 'charge-guide-arrow', '→');
      arrow.setAttribute('aria-hidden', 'true');
      item.append(
        element('strong', 'charge-guide-charge', step.bundled),
        arrow,
        element('span', 'charge-guide-road', road),
      );
      return item;
    }));
    const transitions = index === 0 ? [step] : steps.slice(1, index + 1);
    chain.replaceChildren(...transitions.map(({ transition, detail }) => {
      const item = element('li', 'charge-guide-state');
      item.append(element('strong', 'charge-guide-charge', transition), element('span', '', detail));
      return item;
    }));
    status.textContent = step.status;
  }

  const buttons = steps.map((step, index) => {
    const button = element('button', '', step.label);
    button.type = 'button';
    button.addEventListener('click', () => showStep(index));
    button.addEventListener('keydown', (event) => {
      const target = {
        ArrowLeft: Math.max(0, index - 1),
        ArrowRight: Math.min(steps.length - 1, index + 1),
        Home: 0,
        End: steps.length - 1,
      }[event.key];
      if (target === undefined) return;
      event.preventDefault();
      buttons[target].focus();
      showStep(target);
    });
    controls.append(button);
    return button;
  });

  const result = element('p', 'charge-guide-result');
  result.append(element('strong', '', '도로망 실험 1,738개 조건'),
    '에서 최단시간과 충전 횟수가 같았습니다. 복수 충전 781건의 계산시간 중앙값은 20.88ms에서 1.61ms로 줄었습니다.');
  const traceButton = element('button', 'secondary-button charge-guide-trace', '증분 충전 A* 탐색 보기');
  traceButton.type = 'button';
  traceButton.setAttribute('aria-controls', 'search-demo-trace');
  traceButton.addEventListener('click', openTrace);
  panel.append(title, intro, controls, cards, status, traceButton, result);
  root.replaceChildren(panel);
  showStep(1);
}
