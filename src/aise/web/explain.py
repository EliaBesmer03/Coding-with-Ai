"""Plain-language explanations for the errors a developer meets in the UI.

The raw message stays available (it is precise and useful in a bug report); the explanation
says what happened and what to do next. Matching is on stable fragments of our own messages
and of the exception names that `Workflow` puts in front of them.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Explanation:
    summary: str  # one sentence: what happened
    hint: str  # what the developer can do now
    retry: bool  # trying the same request again is a sensible first step


_RULES: tuple[tuple[tuple[str, ...], Explanation], ...] = (
    (
        ("not code-generatable",),
        Explanation(
            "The approved design cannot be turned into code yet.",
            "Open the design: aise lists the problem there and can fix it in one click.",
            retry=False,
        ),
    ),
    (
        ("ModelUnavailableError", "no model available"),
        Explanation(
            "The language model did not answer (provider outage, time-out or blocked model).",
            "Nothing was changed. Try again in a few minutes.",
            retry=True,
        ),
    ),
    (
        ("StructuredOutputError", "did not return valid structured output"),
        Explanation(
            "The model answered in a form aise could not read.",
            "Nothing was changed. Trying again usually works.",
            retry=True,
        ),
    ),
    (
        ("selected test revision run did not pass",),
        Explanation(
            "The proposed test change failed when aise ran it, so it was not applied.",
            "Discard the proposal and describe the correction again, more precisely.",
            retry=False,
        ),
    ),
    (
        ("pending proposal", "accept or discard it first"),
        Explanation(
            "A proposal is still waiting for your decision.",
            "Accept or discard it first; then continue.",
            retry=False,
        ),
    ),
    (
        ("another operation is still running",),
        Explanation(
            "aise is still working on something else in this project.",
            "Wait until the running step has finished.",
            retry=False,
        ),
    ),
    (
        ("is stale", "plan is stale", "no longer applies"),
        Explanation(
            "The inputs changed after this was prepared.",
            "Update the phase first, then try again.",
            retry=False,
        ),
    ),
    (
        ("must be approved",),
        Explanation(
            "An earlier phase is not approved yet.",
            "Approve the earlier phase first; the pipeline on the left shows which one.",
            retry=False,
        ),
    ),
    (
        ("GateError", "PhaseFailedError"),
        Explanation(
            "aise refused this step because a check did not pass.",
            "Read the message below; it names the check and the file.",
            retry=False,
        ),
    ),
)

_FALLBACK = Explanation(
    "Something went wrong in this step.",
    "Read the message below. Trying again is safe: nothing was applied.",
    retry=True,
)


def explain(message: str) -> Explanation:
    lowered = message.lower()
    for fragments, explanation in _RULES:
        if any(fragment.lower() in lowered for fragment in fragments):
            return explanation
    return _FALLBACK
