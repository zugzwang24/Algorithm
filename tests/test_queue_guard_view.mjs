import assert from 'node:assert/strict';
import test from 'node:test';
import { finishSummary, renderFinished } from '../sites/ev-routing/web/queue-finish-view.js';
import { shockPresentation } from '../sites/ev-routing/web/queue-arrival-shock.js';

function element(tag, text = '', klass) {
  return { tag, text, klass, dataset:{}, children:[], classList:{ toggle() {} },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
  };
}
function allText(node) { return [node.text, ...node.children.map(allText)].join(' '); }
const opts = { english:false, element, time:seconds => Math.round(seconds) + '초' };
const baseline = { totalSeconds:1200, waitSeconds:120, costWon:1000, diversions:0, stationId:'a', station:'A' };
const result = { seed:2, savedSeconds:0, replan:baseline, hold:baseline };
function withGuard(decision, extra) {
  return { ...result, guardedDelta:{ savedSecondsVsReplan:3 }, guarded:{ ...baseline, available:true,
    safety:{ reservePercent:5, switchMarginSeconds:180, initial:decision, final:decision }, ...extra } };
}

test('a confirmed backup and actual charging at that backup are separate decisions', () => {
  const d = { tier:'backup', reason:'initial_backup', stationName:'첫 충전소', stationArrivalSocPercent:8.5,
    backupName:'둘째 충전소', roadDistanceM:1280 };
  const sample = withGuard(d, { stationId:'b', station:'둘째 충전소', arrivalDecision:{ fromName:'첫 충전소',
    toName:'둘째 충전소', action:'switched', reason:'verified_gain', initialWaitSeconds:1200, estimatedSavingSeconds:330 } });
  const output = element('div'); renderFinished(sample,output,opts);
  assert.equal(output.children.filter(x=>x.tag==='article').length,3);
  assert.match(allText(output),/충전한 곳 +둘째 충전소/);
  assert.match(allText(output),/8.5%/); assert.match(allText(output),/1.28 km/);
  assert.match(allText(output),/충전하기 전에 둘째 충전소로 이동했습니다/);
  assert.equal(finishSummary(sample, opts).includes('3초 일찍'),true);
});
test('an unconfirmed backup is not presented as closed or as a guaranteed escape', () => {
  const d = { tier:'low', reason:'initial_low', stationName:'A', stationArrivalSocPercent:4.8 };
  const output = element('div'); renderFinished(withGuard(d, {arrivalDecision:{action:'stayed',reason:'no_backup',
    fromName:'A', initialWaitSeconds:900, estimatedSavingSeconds:null}}),output,opts);
  assert.match(allText(output),/대체 충전소까지 갈 수 있는 경로 미확인/);
  assert.match(allText(output),/5%의 여유를 확인할 수 없습니다/);
  assert.match(allText(output),/이곳의 대기를 선택/);
});
test('two-policy, direct and unavailable results stay readable in both languages', () => {
  for (const english of [false,true]) {
    const options={...opts,english}; const output=element('div');
    renderFinished(result,output,options);
    assert.equal(output.children.length,2);
    const direct=withGuard({ tier:'direct',reason:'initial_direct' },{stationId:null,station:null});
    renderFinished(direct,output,options); assert.match(allText(output),english?/directly/:/목적지까지 직행/);
    const missing={...result,guarded:{available:false}};
    renderFinished(missing,output,options);
    assert.match(allText(output),english?/No feasible route/:/갈 수 있는 경로를 확인하지 못/);
    assert.ok(finishSummary(missing,options));
    assert.doesNotMatch(allText(output),/NaN|undefined/);
  }
});

test('arrival-queue comparison marks only actual diversion and uses total-trip times', () => {
  const base={ startSocPercent:9, primaryArrivalSocPercent:4.99999, heldSeconds:1200, guardedSeconds:1200,
    savedSeconds:0, actualChargedAt:'첫 충전소', decision:{reason:'no_backup',action:'stayed'} };
  const stay=shockPresentation(base);
  assert.match(stay.soc,/4.99%/); assert.match(stay.action,/대기/);
  assert.equal(stay.change,'도착시간 같음');
  const switched=shockPresentation({...base,decision:{action:'switched',reason:'verified_gain'},
    guardedSeconds:1000,savedSeconds:200,actualChargedAt:'다른 충전소'});
  assert.equal(switched.guarded,'16분 40초'); assert.equal(switched.change,'3분 20초 일찍 도착');
  assert.equal(switched.action,'다른 충전소로 우회');
});
