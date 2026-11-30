export function preparePath(coordinates) {
  const distances = [0];
  for (let i = 1; i < coordinates.length; i++) {
    const [startLat, startLon] = coordinates[i - 1];
    const [endLat, endLon] = coordinates[i];
    const latitude = (startLat + endLat) * Math.PI / 360;
    const distance = Math.hypot(endLat - startLat, (endLon - startLon) * Math.cos(latitude));
    distances.push(distances[i - 1] + distance);
  }
  return { coordinates, distances };
}

export function pointOnPath({ coordinates, distances }, progress) {
  const length = distances.at(-1);
  if (progress >= 1 || length === 0) {
    const [lat, lon] = coordinates.at(-1);
    return { origin: { lat, lon } };
  }
  const target = length * progress;
  let low = 1;
  let high = distances.length - 1;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (distances[middle] <= target) low = middle + 1;
    else high = middle;
  }
  const [startLat, startLon] = coordinates[low - 1];
  const [endLat, endLon] = coordinates[low];
  const fraction = (target - distances[low - 1]) / (distances[low] - distances[low - 1]);
  return {
    origin: { lat: startLat + (endLat - startLat) * fraction, lon: startLon + (endLon - startLon) * fraction },
    heading: { lat: endLat, lon: endLon },
    nextIndex: low,
  };
}

export function canUpdateWait(plan) {
  return plan.stop?.approachSeconds > 0 && plan.stop.approachPointCount >= 2;
}

export function keepPlan(plan, point, waitSeconds) {
  return {
    ...plan,
    waitSeconds,
    stop: {
      ...plan.stop,
      waitSeconds,
      approachSeconds: plan.stop.approachSeconds - point.elapsed,
      approachPointCount: plan.stop.approachPointCount - point.nextIndex + 1,
    },
    geometry: [[point.origin.lat, point.origin.lon], ...plan.geometry.slice(point.nextIndex)],
    totalSeconds: plan.totalSeconds - point.elapsed + waitSeconds - plan.waitSeconds,
    driveSeconds: plan.driveSeconds - point.elapsed,
  };
}

export async function replan(request, comparison, selection, point, waitOptions, signal) {
  const data = await request('/api/route', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({
      ...comparison.trip,
      seed: comparison.scenario,
      origin: point.origin,
      heading: point.heading,
      socPercent: point.socPercent,
      ...waitOptions,
    }),
  });
  if (waitOptions.queueEpoch !== undefined && data.queueEpoch !== waitOptions.queueEpoch) {
    throw new Error('재탐색의 대기 기준 시각을 확인할 수 없습니다.');
  }
  const result = data[selection.field]?.find(({ key }) => key === selection.plan.key);
  if (!result) throw new Error('재탐색 결과를 확인할 수 없습니다.');
  return result;
}
