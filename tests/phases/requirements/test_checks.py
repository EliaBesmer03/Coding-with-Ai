import pytest

from aise.phases.requirements import check
from aise.store.requirements import Requirement, RequirementsDoc

DESCRIPTION = (
    "A small todo list where I can add, complete and delete tasks. Completing is most important."
)


def doc(*requirements: Requirement) -> RequirementsDoc:
    return RequirementsDoc(project="todo", requirements=list(requirements))


def req(
    id: str = "REQ-1",
    title: str = "Add a task",
    description: str = "",
    acceptance: list[str] | None = None,
    source: str | None = None,
    type: str = "functional",
) -> Requirement:
    return Requirement.model_validate(
        {
            "id": id,
            "title": title,
            "type": type,
            "priority": "must",
            "description": description,
            "acceptance": ["A new task appears at the end of the list"]
            if acceptance is None
            else acceptance,
            "source": source,
        }
    )


def rules(findings: list) -> list[tuple[str, str | None]]:  # type: ignore[type-arg]
    return [(f.rule, f.requirement_id) for f in findings]


def test_a_clean_document_has_no_findings() -> None:
    clean = doc(req(source="add, complete and delete tasks"))

    assert check(clean, DESCRIPTION) == []


@pytest.mark.parametrize(
    "text",
    [
        "The list loads fast.",
        "The app is user-friendly.",
        "Die Liste lädt schnell.",
        "Die Bedienung ist benutzerfreundlich.",
    ],
)
def test_vague_terms_without_a_measure_are_flagged(text: str) -> None:
    findings = check(doc(req(description=text)), DESCRIPTION)

    assert rules(findings) == [("vague-term", "REQ-1")]


@pytest.mark.parametrize(
    "text",
    [
        "The list loads fast: in under 200 ms for 1000 tasks.",
        "The list responds in less than 2 seconds.",
        "Die Liste lädt schnell, in weniger als 2 Sekunden.",
        "Höchstens 3 Klicks bis zur neuen Aufgabe, also einfach.",
    ],
)
def test_vague_terms_with_a_measure_are_fine(text: str) -> None:
    assert check(doc(req(description=text)), DESCRIPTION) == []


def test_words_that_merely_contain_a_vague_term_are_fine() -> None:
    text = "Das System muss sicherstellen, dass jede Aufgabe einen Titel hat."

    assert check(doc(req(description="Every task has a title. " + text)), DESCRIPTION) == []


def test_vague_terms_in_acceptance_criteria_are_flagged() -> None:
    findings = check(doc(req(acceptance=["Saving is quick"])), DESCRIPTION)

    assert rules(findings) == [("vague-term", "REQ-1")]


def test_functional_requirement_without_acceptance_is_an_error() -> None:
    [finding] = check(doc(req(acceptance=[])), DESCRIPTION)

    assert (finding.rule, finding.severity) == ("missing-acceptance", "error")


def test_non_functional_requirement_may_lack_acceptance() -> None:
    nfr = req(
        id="NFR-1",
        title="Response time",
        type="non-functional",
        acceptance=[],
        description="Every page answers within 300 ms.",
    )

    assert check(doc(nfr), DESCRIPTION) == []


@pytest.mark.parametrize(
    "criterion",
    ["The feature works correctly", "Errors are handled", "Es funktioniert wie erwartet"],
)
def test_untestable_acceptance_is_flagged(criterion: str) -> None:
    findings = check(doc(req(acceptance=[criterion])), DESCRIPTION)

    assert rules(findings) == [("untestable-acceptance", "REQ-1")]


def test_invented_source_quotes_are_errors() -> None:
    [finding] = check(doc(req(source="tasks can be shared with friends")), DESCRIPTION)

    assert (finding.rule, finding.severity) == ("unknown-source", "error")


def test_source_matching_ignores_case_whitespace_and_quotes() -> None:
    assert check(doc(req(source='"Completing   is MOST important"')), DESCRIPTION) == []


def test_answers_count_as_sources() -> None:
    sources = DESCRIPTION + "\nAnswer: Only one user, on the command line."

    assert check(doc(req(source="only one user")), sources) == []


def test_duplicate_titles_are_flagged_on_the_second() -> None:
    findings = check(doc(req(), req(id="REQ-2", title="add a TASK!")), DESCRIPTION)

    assert rules(findings) == [("duplicate", "REQ-2")]


def test_findings_carry_rule_requirement_message_and_severity() -> None:
    [finding] = check(doc(req(description="It is fast.")), DESCRIPTION)

    assert finding.requirement_id == "REQ-1"
    assert "fast" in finding.message
    assert finding.severity == "warning"
