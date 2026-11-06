from pathlib import Path
from typing import Literal

import pytest

from aise.adapters import TestExecutionError
from aise.core import ScriptedLLM
from aise.phases.testing import ExecutionError, TestAgent, load_run_sequence

from .test_agent_draft import context
from .test_sandbox_flow import RecordingAdapter, scripts


@pytest.mark.parametrize("stage", ["daemon", "image_build", "container_run", "report_parse"])
@pytest.mark.asyncio
async def test_typed_execution_failure_is_sanitized_persisted_and_recoverable(
    tmp_path: Path,
    stage: Literal["daemon", "image_build", "container_run", "report_parse"],
) -> None:
    adapter_error = TestExecutionError(stage, "safe failure\n" + "x" * 1000)
    adapter = RecordingAdapter(adapter_error)
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = adapter

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions
    sequence = load_run_sequence(ctx.workspace)
    execution = sequence.runs[0].execution
    assert isinstance(execution, ExecutionError)
    assert execution.stage == stage
    assert execution.error_type == "TestExecutionError"
    assert execution.message == adapter_error.safe_message
    assert 0 < len(execution.recovery) <= 512
    assert sequence.final_full_run_id is None
