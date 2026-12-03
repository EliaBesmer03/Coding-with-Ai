"""Manual acceptance scenario TST-51.

Title: No recurring checkbox is offered when viewing an existing expense
Level: acceptance
Mode: manual
Requirement: REQ-9, criterion 7
Use case: UC-2
Code target: expenses.controller.ExpenseController.index

Arrange:
    Start the application with at least one stored recurring expense.

Action:
    Open the app in a browser and visually inspect each expense list row
    for any recurring checkbox or other recurrence control.

Expected:
    The expense list rows show no recurring checkbox and no way to change
    the recurring value after creation.

Manual reason:
    Judging the rendered list rows in a real browser session is a visual
    check; the absence of update/delete endpoints is covered by automated
    integration tests, so this single UI check is manual.

This file intentionally defines no automated tests: the scenario is a
manual browser check and cannot be executed by pytest.
"""
