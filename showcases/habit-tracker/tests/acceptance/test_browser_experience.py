"""Manual browser-experience acceptance scenarios for the habit tracker.

This module intentionally contains no automated test definitions: the two
mapped scenarios in this file are manual and are verified interactively in a
real desktop browser. Their server-side HTML contract is covered by the
automated controller and system suites.

TST-45 - Any current desktop browser loads the habit list page (CON-1#1)
    Action: Open the app URL in the latest stable release of a major desktop
    browser and look at the habit list.
    Expected: The habit list page loads with the existing habits visible.
    Manual reason: The approved dependencies contain no browser-automation
    package, and verifying real rendering across current desktop browsers
    requires an interactive browser session; the server-side HTML contract it
    exercises is covered by the automated controller and system scenarios.

TST-46 - The app needs no desktop installation step (CON-1#2)
    Action: Starting from a machine without any installed client, open the app
    URL in a current desktop browser.
    Expected: The habit list is usable immediately from the URL with no
    client-side installation step.
    Manual reason: Whether a client install step is required is an environment
    property observed interactively; no approved browser-automation package
    exists to script it.
"""

MANUAL_SCENARIOS = (
    {
        "id": "TST-45",
        "title": "Any current desktop browser loads the habit list page",
        "requirements": ("CON-1",),
        "acceptance": ("CON-1#1",),
        "use_cases": ("UC-1",),
        "action": (
            "Open the app URL in the latest stable release of a major desktop "
            "browser and look at the habit list."
        ),
        "expected": (
            "The habit list page loads with the existing habits visible."
        ),
    },
    {
        "id": "TST-46",
        "title": "The app needs no desktop installation step",
        "requirements": ("CON-1",),
        "acceptance": ("CON-1#2",),
        "use_cases": ("UC-1",),
        "action": (
            "Starting from a machine without any installed client, open the "
            "app URL in a current desktop browser."
        ),
        "expected": (
            "The habit list is usable immediately from the URL with no "
            "client-side installation step."
        ),
    },
)
