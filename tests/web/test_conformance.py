"""Traceability and design conformance are shown, not enforced (advisory checks, C2/C5)."""

from fastapi.testclient import TestClient

from aise.web.conformance import align_instruction

from .test_workspace import approve, create, registry


def test_the_overview_lists_every_requirement_with_its_design_code_and_tests(
    client: TestClient,
) -> None:
    slug = create(client)
    approve(client, slug, "requirements")
    ids = [
        item.id
        for item in registry(client).get(slug).workflow.workspace.requirements().requirements
    ]

    page = client.get(f"/p/{slug}").text

    assert "Traceability" in page
    for trace_id in ids:
        assert f'hx-get="/p/{slug}/trace/{trace_id}"' in page


def test_the_alignment_request_names_each_deviation() -> None:
    text = align_instruction(
        ["sequence-call (TaskService->Task.complete): sequence complete-task requires it"]
    )

    assert "TaskService->Task.complete" in text
    assert "follow the approved design" in text


def test_aligning_without_deviations_is_refused(client: TestClient) -> None:
    slug = create(client)

    response = client.post(f"/p/{slug}/phases/code/align")

    assert response.status_code == 409
