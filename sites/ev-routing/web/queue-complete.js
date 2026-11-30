import { keepPlan, pointOnPath, preparePath } from './queue-route.js';

const interval = 120;

export function arrivalWait(snapshot, stationId, elapsed, model) {
  const queued = snapshot.waits[stationId];
  if (!Number.isFinite(queued)) throw new Error('충전소 대기 관측값이 없습니다.');
  return model === 'persistent' ? Math.max(0, queued - (elapsed - snapshot.queueEpoch * interval)) : queued;
}

function withWait(plan, wait) {
  return { ...plan, totalSeconds: plan.totalSeconds + wait - plan.waitSeconds, waitSeconds: wait,
    stop: plan.stop ? { ...plan.stop, waitSeconds: wait } : null };
}

function fastest(options, snapshot) {
  let best = null;
  for (const option of options) {
    const plan = withWait(option, option.stop ? snapshot.waits[option.stop.stationId] : 0);
    if (!best || plan.totalSeconds < best.totalSeconds) best = plan;
  }
  return best;
}

// Cache only road choices (independent of the queue) and share the station
// clock across both policies. Only snapshots at or before the car's clock
// are exposed to the planner.
export function queueRoads(request, signal) {
  const roads = new Map();
  return async (trip) => {
    const key = JSON.stringify([trip.origin.lat, trip.origin.lon, trip.destination.lat, trip.destination.lon,
      trip.vehicleProfile, trip.batteryKwh, trip.socPercent, trip.heading?.lat, trip.heading?.lon]);
    if (!roads.has(key)) {
      const result = await request('/api/queue/options', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(trip), signal });
      roads.set(key, result.options);
    }
    return roads.get(key);
  };
}

export async function finishPair(trip, seed, model, { request, roads, signal, update = () => {} }) {
  const snapshots = new Map();
  async function observe(elapsed) {
    const epoch = Math.floor(elapsed / interval);
    if (!snapshots.has(epoch)) {
      const snapshot = await request(`/api/waits?seed=${seed}&queueEpoch=${epoch}&queueModel=${model}`, { signal });
      if (snapshot.queueEpoch !== epoch || snapshot.queueModel !== model) throw new Error('대기 관측 시점이 일치하지 않습니다.');
      snapshots.set(epoch, snapshot);
    }
    return snapshots.get(epoch);
  }
  const initial = fastest(await roads(trip), await observe(0));
  if (!initial) return { seed, model, available: false };

  async function complete(adaptive) {
    let plan = initial;
    let elapsed = 0;
    let energy = trip.socPercent;
    const events = [];
    let checks = 0;
    while (adaptive && plan.stop) {
      const tick = (Math.floor(elapsed / interval) + 1) * interval;
      const seconds = tick - elapsed;
      const approach = plan.stop.approachSeconds;
      if (seconds >= approach) break;
      const progress = seconds / approach;
      const path = preparePath(plan.geometry.slice(0, plan.stop.approachPointCount));
      const point = pointOnPath(path, progress);
      if (!point.heading) break;
      point.elapsed = seconds;
      energy += (plan.stop.arrivalSocPercent - energy) * progress;
      const snapshot = await observe(tick);
      const prior = keepPlan(plan, point, snapshot.waits[plan.stop.stationId]);
      const revised = fastest(await roads({ ...trip, origin: point.origin, heading: point.heading, socPercent: energy }), snapshot);
      checks += 1;
      // Only strict improvements over the incumbent can change the route.
      if (revised && revised.totalSeconds < prior.totalSeconds - 0.01) {
        const event = { clockSeconds: tick, from: prior.stop.stationId, fromName: prior.stop.name,
          to: revised.stop?.stationId ?? null, toName: revised.stop?.name ?? null,
          estimatedSavingSeconds: +(prior.totalSeconds - revised.totalSeconds).toFixed(2) };
        events.push(event);
        plan = revised;
      } else {
        plan = prior;
      }
      elapsed = tick;
      update({ seed, model, elapsed, checks });
    }
    const stationArrival = plan.stop ? elapsed + plan.stop.approachSeconds : null;
    const lockedWait = plan.stop ? arrivalWait(await observe(stationArrival), plan.stop.stationId, stationArrival, model) : 0;
    const total = elapsed + plan.driveSeconds + plan.chargeSeconds + lockedWait;
    return {
      totalSeconds: +total.toFixed(2), driveSeconds: +(elapsed + plan.driveSeconds).toFixed(2),
      waitSeconds: +lockedWait.toFixed(2), chargeSeconds: plan.chargeSeconds, costWon: plan.totalCostWon,
      station: plan.stop?.name ?? null, stationId: plan.stop?.stationId ?? null, energyKwh: plan.stop?.energyKwh ?? 0,
      arrivalSocPercent: plan.arrivalSocPercent, stationArrivalSeconds: stationArrival === null ? null : +stationArrival.toFixed(2),
      checks, diversions: events.filter(event => event.from !== event.to).length, events,
    };
  }
  const hold = await complete(false);
  const replan = await complete(true);
  return { seed, model, available: true, initialStation: initial.stop?.name ?? null, hold, replan,
    savedSeconds: +(hold.totalSeconds - replan.totalSeconds).toFixed(2), savedWon: +(hold.costWon - replan.costWon).toFixed(2) };
}
