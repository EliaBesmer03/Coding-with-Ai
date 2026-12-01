"""Independent model calls of one phase run concurrently, bounded by the configured limit."""

import asyncio

import pytest

from aise.core import AgentRunner, ScriptedLLM


@pytest.mark.asyncio
async def test_gather_keeps_the_order_of_its_inputs_and_runs_them_concurrently() -> None:
    runner = AgentRunner(ScriptedLLM([]), parallel_calls=3)
    running = 0
    peak = 0

    async def call(index: int) -> int:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01 * (5 - index))  # later inputs finish first
        running -= 1
        return index

    results = await runner.gather([call(index) for index in range(5)])

    assert results == [0, 1, 2, 3, 4]
    assert peak == 3  # bounded by the limit, and really concurrent


@pytest.mark.asyncio
async def test_one_parallel_call_means_strictly_one_after_another() -> None:
    runner = AgentRunner(ScriptedLLM([]), parallel_calls=1)
    order: list[str] = []

    async def call(name: str) -> str:
        order.append(f"start {name}")
        await asyncio.sleep(0)
        order.append(f"end {name}")
        return name

    await runner.gather([call("a"), call("b")])

    assert order == ["start a", "end a", "start b", "end b"]


def test_the_limit_comes_from_the_model_config() -> None:
    from aise.core.config import Limits

    assert Limits().parallel_calls == 4
