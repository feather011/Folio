"""进程内运行订阅；断开订阅不拥有也不会取消执行任务。"""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable
from uuid import UUID

logger = logging.getLogger(__name__)


@dataclass
class _Run:
    queues: set = field(default_factory=set)
    task: asyncio.Task | None = None


class LocalRunSubscriptions:
    """只转发实时事件，不跨订阅缓存敏感正文或伪造已丢失的工具调用。"""

    def __init__(self, queue_size: int = 128):
        if queue_size < 2:
            raise ValueError('Subscription queue must hold at least two events.')
        self._runs: dict[UUID, _Run] = {}
        self._queue_size = queue_size

    def start(self, run_id: UUID, source: AsyncIterator[str], *,
              on_error: Callable[[Exception], Awaitable[None]] | None = None):
        if run_id in self._runs:
            raise ValueError('Run execution already exists.')
        run = _Run()
        self._runs[run_id] = run
        subscriber = self._attach(run)
        run.task = asyncio.create_task(self._produce(run_id, run, source, on_error))
        return subscriber

    def subscribe(self, run_id: UUID):
        run = self._runs.get(run_id)
        return None if run is None else self._attach(run)

    def _attach(self, run: _Run):
        queue = asyncio.Queue(maxsize=self._queue_size)
        run.queues.add(queue)

        async def consume():
            sequence = 0
            seen_calls = set()
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        return
                    event = json.loads(item)
                    kind, payload = event['type'], event['payload']
                    if kind == 'tool-started':
                        seen_calls.add(payload['call_id'])
                    elif kind == 'tool-completed' and payload['call_id'] not in seen_calls:
                        # 新订阅者未见到调用开始，不能构造虚假的工具事件对。
                        continue
                    sequence += 1
                    event['sequence'] = sequence
                    yield json.dumps(event, ensure_ascii=False, separators=(',', ':')) + '\n'
            finally:
                run.queues.discard(queue)
        return consume()

    async def _produce(self, run_id, run, source, on_error):
        try:
            async for item in source:
                for queue in tuple(run.queues):
                    if queue.full():
                        # 慢订阅者断开并通过持久状态恢复；执行不能被客户端背压拖死。
                        while not queue.empty():
                            queue.get_nowait()
                        queue.put_nowait(None)
                        run.queues.discard(queue)
                    else:
                        queue.put_nowait(item)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning('Run producer stopped (%s)', type(error).__name__)
            # 转发层意外异常时同步收口持久 Run；不能只关闭 SSE 让数据库状态悬挂。
            if on_error is not None:
                try:
                    await on_error(error)
                except Exception as close_error:
                    logger.warning('Run producer failure settlement failed (%s)', type(close_error).__name__)
        finally:
            for queue in tuple(run.queues):
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(None)
            self._runs.pop(run_id, None)

    async def shutdown(self):
        tasks = [run.task for run in self._runs.values() if run.task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
