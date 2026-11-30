import assert from 'node:assert/strict';
import test from 'node:test';
import { arrivalWait, finishPair } from '../sites/ev-routing/web/queue-complete.js';

const trip = { origin:{ lat:36, lon:127 }, destination:{ lat:36, lon:127.04 }, socPercent:12 };
function option(id, approach, onward) {
  return {
    available: true, stationId:id, geometry:[[36,127],[36,127.01],[36,127.02],[36,127.04]],
    driveSeconds:approach + onward, waitSeconds:0, chargeSeconds:60, totalSeconds:approach + onward + 60,
    totalCostWon:1000, arrivalSocPercent:5,
    stop:{ stationId:id, name:id, approachSeconds:approach, approachPointCount:3,
      arrivalSocPercent:8, departureSocPercent:22, energyKwh:4.9 },
  };
}
function clock(fields) {
  return async (url) => {
    const query = new URL(url,'http://localhost').searchParams;
    const epoch = +query.get('queueEpoch');
    return { queueEpoch:epoch,queueModel:query.get('queueModel'),waits:fields[epoch] };
  };
}

test('the station snapshot at exact arrival applies to both policies before locking service', async () => {
  const settled = await finishPair(trip,1,'independent',{
    request:clock([{ A:0 },{ A:840 }]), roads:async () => [option('A',120,240)],
  });
  assert.equal(settled.hold.totalSeconds,1260);
  assert.equal(settled.replan.totalSeconds,1260);
  assert.equal(settled.replan.checks,0);
});

test('a projected gain can reverse by arrival; hold and replan use their own arrival clocks', async () => {
  const provider = async t => t.heading ? [option('B',130,50)] : [option('A',250,80)];
  const result = await finishPair(trip,1,'independent',{
    request:clock([{ A:0,B:0 },{ A:500,B:0 },{ A:0,B:800 }]), roads:provider,
  });
  assert.equal(result.hold.station,'A');
  assert.equal(result.replan.station,'B');
  assert.equal(result.replan.diversions,1);
  assert.ok(result.replan.events[0].estimatedSavingSeconds>0);
  assert.ok(result.savedSeconds<0);
});

test('persistent backlog drains between ticks and never becomes negative', () => {
  const snapshot = { queueEpoch:2,waits:{ M:60 } };
  assert.equal(arrivalWait(snapshot,'M',281,'persistent'),19);
  assert.equal(arrivalWait(snapshot,'M',320,'persistent'),0);
  assert.equal(arrivalWait(snapshot,'M',281,'independent'),60);
});

test('an impossible initial journey produces an explicit paired failure',async () => {
  const run=await finishPair(trip,2,'persistent',{ request:clock([{}]),roads:async()=>[] });
  assert.equal(run.available,false);
});
