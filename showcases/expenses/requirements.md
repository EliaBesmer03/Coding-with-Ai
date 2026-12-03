---
project: expenses
version: 4
---

## CON-1 · Web app opened in a browser
- type: constraint
- priority: must
- source: "A small web app to track my expenses."

The expense tracker is a web application that the user opens in a browser; no desktop or mobile installation is required.

**Acceptance**
- Opening the app's URL in a browser displays the expense tracker interface.
- The interface provides an expense entry form, an expense list and a monthly per-category total view.

## REQ-1 · Add an expense with a positive amount, category, date and optional recurring flag
- type: functional
- priority: must
- source: "I want to add an expense with an amount, a category and a date"

As a user I want to record a new expense by entering an amount greater than zero with at most two decimal places, a category, a date and an optional 'recurring' checkbox so that it becomes part of my expense history.

**Acceptance**
- The entry form has an amount field, a category field, a date field and an optional 'recurring' checkbox.
- Submitting a numeric amount greater than zero with at most two decimal places, a category that is not empty after trimming whitespace, and a valid date with the recurring checkbox unchecked creates exactly one new non-recurring expense.
- Submitting the same valid entries with the recurring checkbox checked creates exactly one new recurring expense.
- After submission, the new expense appears in the expense list with the entered amount, category and date.
- Submitting with the amount, category or date empty does not create an expense and shows a validation message for the missing field.
- Submitting with a category consisting only of whitespace (e.g. '   ') does not create an expense and shows a category validation message.
- Entering a non-numeric amount (e.g. 'abc') does not create an expense and shows a validation message.
- Entering an invalid date (e.g. 2024-02-30) does not create an expense and shows a validation message.
- Entering an amount whose numeric value has more than two decimal places (e.g. 12.345) does not create an expense and shows a validation message.

## REQ-2 · Amounts are shown in CHF with two decimals; more than two decimals is rejected
- type: functional
- priority: must
- source: "Amounts are in CHF."

All monetary amounts are Swiss francs and are displayed with the CHF currency indicator and exactly two decimal places, in the expense list, the monthly per-category totals and the monthly grand total. An amount whose numeric value has more than two decimal places is rejected at entry; trailing zeros in the entered text do not count, so 12.500 is equal to 12.5 and is accepted and stored as 12.50.

**Acceptance**
- An expense entered with amount 12.50 is shown in the expense list as CHF 12.50.
- Every amount in the expense list, the monthly per-category totals and the monthly grand total is labelled with CHF.
- Amounts are displayed with exactly two decimal places.
- An amount entered as 12.5 is stored as 12.50 and displayed as CHF 12.50.
- A monthly per-category total of 50 is displayed as CHF 50.00.
- Entering an amount whose numeric value has more than two decimal places (e.g. 12.345) does not create an expense and shows a validation message.
- Entering an amount with trailing zeros but a numeric value of at most two decimal places (e.g. 12.500) creates an expense stored as 12.50 and displayed as CHF 12.50.

## REQ-3 · Categories are free text matched ignoring whitespace and case
- type: functional
- priority: must
- source: "category matching trims whitespace and ignores case"

There is no predefined category list; the user types a category name when adding an expense. Category matching trims leading and trailing whitespace and ignores letter case, so categories that are identical after trimming and case-folding are summed together. A category that is empty after trimming is invalid.

**Acceptance**
- The category field is a free-text input, not a fixed dropdown list.
- A category name that has never been used before can be saved without any prior setup step.
- Expenses whose category text is 'Food', 'food' or ' Food ' appear as one category line in the monthly per-category totals containing all such expenses.
- Submitting a category consisting only of whitespace does not create an expense and shows a validation message.

## REQ-4 · Expense list sorted by date, newest first, with recurring expenses listed once
- type: functional
- priority: must
- source: "the expense list is sorted by date, newest first"

As a user I want to see a list of all my recorded expenses, sorted by date with the newest expense first, so that I can review what I have spent. A recurring expense appears exactly once in the list, at its own date.

**Acceptance**
- The list shows every recorded expense with its amount, category and date.
- Expenses dated 2024-03-10 and 2024-03-01 are listed with the 2024-03-10 expense above the 2024-03-01 expense.
- After adding an expense, the list contains one more row than before and includes the newly added expense.
- With a recurring expense of CHF 15.00 in 'Food' dated 2024-01-15 stored, the expense list contains exactly one row for it, showing the date 2024-01-15, regardless of which month is selected in the monthly view or on which date the page is opened.
- The number of rows in the expense list equals the number of stored expenses, no matter how many months lie after the dates of recurring expenses.
- When no expenses exist, the list shows an empty-state message instead of an error.

## REQ-5 · Total per category for a month selected with a month picker, including recurring expenses
- type: functional
- priority: must
- source: "the month is selected with a month picker"

As a user I want to select a month with a month picker and see the sum of my expenses per category for that month so that I know where my money went. A recurring expense counts in the per-category totals of its own month and of every later month, regardless of its day.

**Acceptance**
- The user selects a month using a month picker.
- Given expenses of CHF 20.00 and CHF 30.00 in 'Food' and CHF 10.00 in 'Travel' in March 2024, selecting 2024-03 shows 'Food: CHF 50.00' and 'Travel: CHF 10.00'.
- A non-recurring expense dated outside the selected month is not included in the totals (e.g. a non-recurring expense dated 2024-02-28 is not counted when 2024-03 is selected).
- A category appears in the selected month's totals if at least one non-recurring expense of that category has a date inside the month, or at least one recurring expense of that category has a date in that month or earlier (e.g. a category whose only expense is a recurring one dated 2024-01-15 appears for 2024-05 but not for 2023-12).
- A recurring expense of CHF 15.00 in 'Food' dated 2024-01-15 is counted in the 'Food' total for 2024-01, 2024-02, 2024-03 and 2024-12.
- A recurring expense dated 2024-01-15 is not included in the monthly totals for 2023-12 or any earlier month.
- Given a recurring expense of CHF 15.00 in 'Food' dated 2024-01-15 and a non-recurring expense of CHF 5.00 in 'Travel' dated 2024-05-02, selecting 2024-05 shows exactly 'Food: CHF 15.00' and 'Travel: CHF 5.00', and no other category lines.

## REQ-6 · Data persists across restarts in a server-side SQLite database file
- type: functional
- priority: must
- source: "data is stored server-side in a SQLite database file"

Recorded expenses, including their recurring flag, are stored server-side in a SQLite database file so that they are still available after the application process is stopped and started again.

**Acceptance**
- After adding expenses, stopping the application process, starting it again and reloading the page, the expense list shows the same expenses with unchanged amount, category and date.
- After the same restart procedure, the monthly per-category total for a month containing stored expenses is unchanged.
- Clearing browser storage does not remove expenses because the expenses are stored in the server-side SQLite database file.
- After adding an expense, the server-side SQLite database file exists and querying it returns a stored expense row with the entered amount, category and date.
- After adding an expense with the recurring checkbox checked, restarting the application process and reloading the page, the expense still counts as recurring: it appears in the monthly totals of every later month.
- Querying the server-side SQLite database file returns the recurring flag of the stored expense exactly as it was entered.

## CON-2 · Single user without login
- type: constraint
- priority: must
- source: "Single user, no login (no authentication/authorisation needed)."

The app serves exactly one user; there is no registration, login or access control, and no multi-user data separation.

**Acceptance**
- No screen asks for a username, password or other credentials.
- Opening the app shows the expense list directly, without a login step.
- All stored expenses are visible without authentication.

## REQ-7 · Grand total over all categories for the selected month, including recurring expenses
- type: functional
- priority: must
- source: "the monthly view shows a grand total over all categories"

The monthly view shows a grand total equal to the sum of all per-category totals for the selected month, including the projected recurring expenses of that month.

**Acceptance**
- Given expenses of CHF 20.00 and CHF 30.00 in 'Food' and CHF 10.00 in 'Travel' in March 2024, selecting 2024-03 shows a grand total of CHF 60.00.
- The grand total equals the sum of the displayed per-category totals for the selected month.
- Changing the selected month updates the grand total to the sum for the newly selected month.
- A recurring expense of CHF 15.00 dated 2024-01-15 and a non-recurring expense of CHF 5.00 dated 2024-03-02 give a grand total of CHF 20.00 for 2024-03 and CHF 15.00 for 2024-06.
- A recurring expense dated 2024-01-15 is not added to the grand total of 2023-12 or any earlier month.

## REQ-8 · Reject zero and negative amounts
- type: functional
- priority: must
- source: "amounts must be greater than zero."

An expense can only be recorded with an amount greater than zero, whether or not the recurring checkbox is checked.

**Acceptance**
- Submitting an amount of 0 does not create an expense and shows a validation message.
- Submitting a negative amount such as -5.00 does not create an expense and shows a validation message.
- Submitting an amount of 0.01 creates an expense.
- Submitting an amount of 0 with the recurring checkbox checked does not create an expense and shows a validation message.

## CON-3 · Expenses cannot be edited, deleted or stopped
- type: constraint
- priority: must
- source: "expenses cannot be edited or deleted"

Recorded expenses are immutable: the app provides no way to change or remove an existing expense. In particular, a recurring expense cannot be edited, deleted, or stopped from recurring after it has been created.

**Acceptance**
- Expense list rows show no edit or delete controls.
- No UI action changes or removes an existing expense after it has been added.
- There is no endpoint or UI control that modifies or deletes a stored expense.
- The expense list shows no control to stop, pause or end the recurrence of a recurring expense.
- A recurring expense created on 2024-01-15 continues to be counted in the monthly totals of every later month, and no UI action or endpoint can end this.

## REQ-9 · Optional recurring flag set at creation, projected into every later month
- type: functional
- priority: must

As a user I want to mark an expense as recurring when I create it, so that a single stored expense is counted in its own month and in every later month without storing additional copies. The recurring choice is only available at creation and cannot be changed afterwards.

**Acceptance**
- The entry form contains an optional 'recurring' checkbox that is unchecked by default.
- Creating an expense with the checkbox unchecked stores one non-recurring expense that is counted only in its own month.
- Creating an expense with the checkbox checked stores exactly one expense row carrying a recurring flag; no copies for later months are stored in the database file.
- A recurring expense dated 2024-01-15 is counted in the monthly per-category totals and grand total of 2024-01, 2024-02, 2024-03 and 2024-12, regardless of the day of month (15).
- A recurring expense dated 2024-01-15 is not counted in the monthly totals of 2023-12 or any earlier month.
- The expense list contains a recurring expense exactly once, however many months exist after its date.
- The recurring checkbox is not offered when viewing an existing expense; its value cannot be changed after creation.
