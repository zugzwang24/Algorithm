"""Repeatable charging queues. Both policies observe one exogenous station clock."""

from functools import lru_cache
from hashlib import sha256

from route_engine import QUEUE_UPDATE_INTERVAL_SECONDS, wait_seconds


QUEUE_MODELS = ("independent", "persistent")
BLOCK_SIZE = 32


@lru_cache(maxsize=8192)
def _workload_block(seed: int, station_id: str, block: int) -> tuple[int, ...]:
    # One effective service queue. Every tick processes two minutes of work.
    # One quarter of the ticks bring a new 3–12 minute service job.
    end_previous = _workload_block(seed, station_id, block - 1)[-1] if block else 0
    workload = end_previous
    timeline = []
    for index in range(BLOCK_SIZE):
        epoch = block * BLOCK_SIZE + index
        if epoch == 0:
            workload = wait_seconds(seed, station_id)
        else:
            key = f"ev-service-work-v1:{seed}:{station_id}:{epoch}"
            draw = int.from_bytes(sha256(key.encode()).digest()[:8], "big")
            new_work = (3 + draw // 4 % 10) * 60 if draw % 4 == 0 else 0
            workload = max(0, workload - QUEUE_UPDATE_INTERVAL_SECONDS) + new_work
        timeline.append(workload)
    return tuple(timeline)


def queue_wait(seed: int, station_id: str, epoch: int, model: str) -> int:
    if model == "independent":
        return wait_seconds(seed, station_id, queue_epoch=epoch)
    if model != "persistent" or epoch < 0:
        raise ValueError("대기시간 모형과 시점을 확인해 주세요.")
    block, offset = divmod(epoch, BLOCK_SIZE)
    return _workload_block(seed, station_id, block)[offset]
