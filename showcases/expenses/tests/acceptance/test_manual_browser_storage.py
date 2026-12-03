"""
# Test acceptance · expenses

## TST-1 · Category accepts a previously unseen free-text name

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_category.py`
- Action: Call Category.from_text('Gifts') and read the resulting display name.
- Expected: The call returns a Category whose display name is 'Gifts'; no prior category setup step is required to save a never-used category name.

## TST-10 · Money parsing rejects a non-numeric amount

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Parse the text with Money.from_text.
- Expected: A ValidationError for the amount field is raised and no Money value is produced.

## TST-11 · Money parsing rejects zero and negative amounts

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Parse each text separately with Money.from_text.
- Expected: Each parse raises a ValidationError for the amount field; neither zero nor a negative amount is accepted.

## TST-12 · Service rejects invalid amount, category and date input without saving

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call add_expense four times on separate fresh doubles: with category '   ', with amount 'abc', with date '2024-02-30', and with amount '12.345'.
- Expected: Each call raises a ValidationError naming the offending field (category, amount, date, amount respectively) and the repository double records no save call, so no expense is created.

## TST-13 · Service rejects missing required fields without saving

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call add_expense with an empty amount, then with an empty category, then with an empty date, keeping the other fields valid in each call.
- Expected: Each call raises a ValidationError for the missing field and the repository double records no save call; no expense is created for any of the three submissions.

## TST-14 · Service creates exactly one recurring expense when the flag is set

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call add_expense('15.00', 'Food', '2024-01-15', '', True).
- Expected: Exactly one Expense is returned and exactly one save is recorded; the saved expense carries the recurring flag True with the entered amount, category and date and no copies are stored.

## TST-15 · Service creates exactly one non-recurring expense from valid input

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call add_expense('12.50', 'Food', '2024-03-10', 'lunch', False).
- Expected: Exactly one non-recurring Expense is returned and exactly one save is recorded with the recurring flag False and the supplied amount, category, date and note.

## TST-16 · Zero amount with the recurring checkbox checked is rejected

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call add_expense('0', 'Food', '2024-03-10', '', True).
- Expected: A ValidationError for the amount field is raised and the repository double records no save call; an amount of zero is rejected even when the recurring checkbox is checked.

## TST-17 · Monthly totals contain only the categories projected into the month

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call monthly_totals(2024, 5) and read the category lines and the grand total.
- Expected: The result has exactly two lines, Food at CHF 15.00 and Travel at CHF 5.00, and no other category lines.

## TST-18 · Grand total equals the sum of the displayed category totals

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call monthly_totals for the month containing those expenses and add up the totals of the returned category lines.
- Expected: The grand total of the result equals the sum of the category line totals; for the supplied data both are CHF 60.00.

## TST-19 · Monthly totals group categories ignoring whitespace and case

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call monthly_totals(2024, 3).
- Expected: The result contains one Food line totalling CHF 50.00 and one Travel line totalling CHF 10.00, because categories that are identical after trimming and case-folding are summed together.

## TST-2 · Category rejects a whitespace-only name

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_category.py`
- Action: Call Category.from_text('   ').
- Expected: A ValidationError for the category field is raised and no Category value is produced, so an all-whitespace category is invalid.

## TST-20 · Monthly totals for a month without expenses show no lines and zero grand total

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_service.py`
- Action: Call monthly_totals(2024, 3) and read the category lines and the grand total.
- Expected: The result has no category lines and a grand total shown as 'CHF 0.00'.

## TST-21 · Recurring expense created through the controller is projected into later months

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.create('15.00', 'Food', '2024-01-15', '', True), then call controller.monthly for 2024-01, 2024-02, 2024-03 and 2024-12.
- Expected: Each of the four rendered months shows a Food total of CHF 15.00 and a grand total of CHF 15.00; only one row is stored in the database.

## TST-22 · Controller renders the newly created expense in the list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.create('12.50', 'Food', '2024-03-10', '', False), then read the stored expenses through find_all_newest_first.
- Expected: The rendered page contains the new expense and the stored list holds exactly one expense with amount 12.50, category Food and date 2024-03-10; the list contains one row more than before and includes the newly added expense.

## TST-23 · Controller renders a validation message and creates no expense for invalid input

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.create once with an empty amount and valid remaining fields, and once with amount '12.345' and valid remaining fields.
- Expected: Each rendered page displays a validation message for the rejected field, and the stored expense list remains empty after both submissions.

## TST-24 · Expense list page shows the empty-state message when nothing is stored

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.index().
- Expected: The rendered page shows an empty-state message instead of an error and lists no expense rows.

## TST-25 · Expense list shows stored amounts in CHF with two decimals

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.index().
- Expected: The rendered list shows the expense's amount as 'CHF 12.50' together with its category Food and its date 2024-03-10.

## TST-26 · Changing the selected month updates the grand total

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.monthly(2024, 3) and then controller.monthly(2024, 6).
- Expected: The March 2024 page shows a grand total of CHF 20.00 and the June 2024 page shows a grand total of CHF 15.00, so changing the month updates the grand total.

## TST-27 · Monthly view with no expenses shows no category lines and a zero grand total

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.monthly(2024, 3).
- Expected: The monthly section of the rendered page contains no category lines and shows the grand total 'CHF 0.00'.

## TST-28 · Monthly view renders the per-category lines and the grand total

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Call controller.monthly(2024, 3).
- Expected: The rendered monthly view shows 'Food: CHF 50.00' and 'Travel: CHF 10.00' as category lines and a grand total of CHF 60.00.

## TST-29 · Non-recurring expense is counted only in its own month

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_service.py`
- Action: Call monthly_totals(2024, 3) and monthly_totals(2024, 4).
- Expected: The March 2024 result contains a Food line of CHF 12.50 and grand total CHF 12.50, while the April 2024 result contains no category lines and a grand total of CHF 0.00, because the non-recurring expense is counted only in its own month.

## TST-3 · Category matching key trims whitespace and ignores case

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_category.py`
- Action: Read the matching key and the display name of each of the three Category values.
- Expected: All three texts yield the same matching key, while each display name is the trimmed original text; categories identical after trimming and case-folding match each other.

## TST-30 · Repository list returns one row per stored recurring expense

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Call find_all_newest_first.
- Expected: The returned list contains exactly one expense for the recurring row, dated 2024-01-15, no matter how many months lie after that date.

## TST-31 · Repository list is ordered newest first

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Call find_all_newest_first.
- Expected: The list contains the 2024-03-10 expense above the 2024-03-01 expense, i.e. sorted by date with the newest first.

## TST-32 · Month query excludes non-recurring expenses dated outside the month

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Call find_by_month(2024, 3).
- Expected: The returned list contains no expense, because the non-recurring expense dated 2024-02-28 lies outside the selected month 2024-03.

## TST-33 · Month query excludes recurring expenses from months before their own

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Call find_by_month(2023, 12).
- Expected: The returned list contains no expense, because a recurring expense dated 2024-01-15 is not projected into 2023-12 or any earlier month.

## TST-34 · Month query projects a recurring expense into its own and later months

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Call find_by_month for 2024-01, 2024-02, 2024-03 and 2024-12.
- Expected: Each of the four month queries returns the single recurring expense, so it is projected into its own month and every later month regardless of its day of month.

## TST-35 · Stored recurring flag round-trips through the SQLite file

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Open the SQLite file directly, select the recurring column of the stored rows, and also read the expenses back with find_all_newest_first.
- Expected: The database row for the recurring expense stores the recurring flag exactly as entered and the non-recurring row stores it as false; both flags are returned unchanged when the rows are read back.

## TST-36 · SQLite file holds a row with the entered amount, category and date

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_storage.py`
- Action: Save a non-recurring expense of 12.50 in Food dated 2024-03-10, then query the SQLite database file directly for the stored expense rows.
- Expected: The database file exists after saving and a query returns a stored expense row whose amount, category and date match the entered 12.50, Food and 2024-03-10.

## TST-37 · Expense list row count equals the number of stored expenses

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Call controller.index() and compare the number of rendered expense entries with the number of rows returned by find_all_newest_first.
- Expected: The expense list shows exactly three entries, equal to the number of stored expenses, because no recurring copies are rendered for later months and the recurring expense appears exactly once.

## TST-38 · Recurring checkbox is unchecked by default on the entry form

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request the index page and inspect the rendered recurring checkbox markup.
- Expected: The rendered entry form contains an optional recurring checkbox that is not pre-selected, so the default is not recurring.

## TST-39 · No screen asks for credentials

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request the index page and inspect the rendered response for username or password input fields.
- Expected: The index response contains no username, password or other credential input, so no screen asks for credentials.

## TST-4 · Expense creation preserves the recurring flag and the note

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_expense.py`
- Action: Call Expense.create(amount, category, date, 'lunch', True) and read the recurring and note attributes.
- Expected: The created Expense carries the recurring flag True and the note 'lunch' alongside the supplied amount, category and date, unchanged.

## TST-40 · All stored expenses are visible without authentication

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request the index page without sending any credentials, cookie or authentication header.
- Expected: The unauthenticated response lists the stored expense with its amount and category without any login step, so opening the app shows the expense list directly and all stored expenses are visible without authentication.

## TST-41 · HTTP monthly route returns the grand total for the requested month

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request /monthly?month=2024-03, then /monthly?month=2024-06, then /monthly?month=2023-12.
- Expected: The March 2024 response shows a grand total of CHF 20.00, the June 2024 response CHF 15.00, and the December 2023 response CHF 0.00, because the recurring expense is not counted before its own month.

## TST-42 · HTTP monthly route projects a recurring expense into later months only

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request /monthly?month=2023-12 and /monthly?month=2024-05.
- Expected: The December 2023 response shows no Food category line, while the May 2024 response shows a Food line of CHF 15.00, since a single recurring expense dated 2024-01-15 appears from its own month onwards.

## TST-43 · Rendered expense rows contain no edit, delete or stop-recurrence controls

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Call controller.index() and inspect the rendered expense entries for edit, delete, stop or pause controls.
- Expected: The rendered list shows the expenses without any edit, delete, stop, pause or end-recurrence control on the rows.

## TST-44 · Index page provides the entry form, expense list and monthly view

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Request the index page.
- Expected: The rendered interface contains an expense entry form with amount, category, date and recurring inputs, where the category input is a free-text text field rather than a fixed dropdown; it also contains an expense list section and a monthly per-category totals section.

## TST-45 · No endpoint modifies or deletes a stored expense

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Send POST requests to /expenses/1/edit, /expenses/1/delete, /expenses/1/stop and PUT/DELETE requests to /expenses/1, then read the stored expenses and request /monthly?month=2024-06.
- Expected: No request succeeds in changing the stored data: the stored expense list is unchanged with one recurring expense, and the June 2024 monthly view still counts it; no UI action or endpoint changes or removes an existing expense.

## TST-46 · Expenses persist across application restarts with unchanged list and totals

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Discard the first application instance, build a new application via create_app over the same database file path, then request the index page and /monthly?month=2024-03.
- Expected: After the restart the index page lists both expenses with unchanged amount, category and date, and the March 2024 monthly view shows the same per-category totals as before the restart.

## TST-47 · Recurring flag survives an application restart

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Discard the application instance, build a new application via create_app over the same database file, then request /monthly?month=2024-06.
- Expected: After the restart the June 2024 monthly view still shows the Food total of CHF 15.00, so the stored expense still counts as recurring in every later month.

## TST-48 · A recurring expense keeps counting in later months after mutation attempts

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_web.py`
- Action: Attempt to stop the recurrence through POST and form-based requests to plausible stop/end endpoints, then request /monthly for 2024-02, 2024-03 and 2024-12.
- Expected: Every later month still shows the Food total of CHF 15.00 after the attempts, so no UI action or endpoint can end the recurrence.

## TST-49 · Selecting a month with the month picker updates the monthly view

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_browser_month_picker.py`
- Action: Open the app in a browser, use the month picker to choose a different month and observe the monthly view.
- Expected: The month picker lets the user select a month and the per-category totals and grand total shown correspond to the selected month.
- Manual reason: Interacting with a native browser month-picker widget requires a real browser; no browser-automation package is in the approved dependencies, and the resulting month request is covered by automated HTTP tests instead.

## TST-5 · Adding two CHF amounts yields a two-decimal formatted total

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Add the two Money values with Money.add and format the result with Money.format.
- Expected: The sum is labelled with CHF and shown with exactly two decimals as 'CHF 50.00'.

## TST-50 · Opening the app URL in a browser shows the expense tracker interface

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_browser_open.py`
- Action: Open the application URL in an ordinary desktop browser and observe the first rendered page.
- Expected: The browser displays the expense tracker interface directly, with no installation step and no login step.
- Manual reason: Showing the app in a real browser cannot be automated: the approved dependencies contain no browser-automation package, so the browser-rendered interface check requires a manual acceptance check; the underlying HTTP contract is covered by automated integration tests.

## TST-51 · No recurring checkbox is offered when viewing an existing expense

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_browser_recurring_checkbox.py`
- Action: Open the app in a browser and visually inspect each expense list row for any recurring checkbox or other recurrence control.
- Expected: The expense list rows show no recurring checkbox and no way to change the recurring value after creation.
- Manual reason: Judging the rendered list rows in a real browser session is a visual check; the absence of update/delete endpoints is covered by automated integration tests, so this single UI check is manual.

## TST-52 · Clearing browser storage does not remove expenses

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_browser_storage.py`
- Action: Clear the browser's cookies, local storage and site data, then reload the app URL.
- Expected: After clearing browser storage the expense list still shows the same expenses, because they are stored in the server-side SQLite database file.
- Manual reason: Clearing browser storage requires driving a real browser profile, which the approved dependencies cannot automate; server-side persistence itself is covered by automated restart tests.

## TST-6 · Money formatting uses the CHF indicator and exactly two decimals

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Format both Money values with Money.format.
- Expected: Both formatted values are 'CHF 12.50': every amount carries the CHF indicator and exactly two decimal places.

## TST-7 · Money parsing accepts the smallest positive amount

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Parse the text with Money.from_text and format the resulting Money.
- Expected: A Money value is produced and formats as 'CHF 0.01'; an amount of 0.01 is above zero and therefore accepted.

## TST-8 · Money parsing accepts two decimals and trailing zeros

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Parse each text with Money.from_text, then read the decimal value and the formatted text of each result.
- Expected: Each parsed amount has the numeric value 12.50 and formats as 'CHF 12.50'; trailing zeros in the entered text do not make an amount invalid.

## TST-9 · Money parsing rejects amounts with more than two decimal places

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_money.py`
- Action: Parse the text with Money.from_text.
- Expected: A ValidationError for the amount field is raised and no Money value is produced, so an amount with more than two decimal places cannot be recorded.
"""
