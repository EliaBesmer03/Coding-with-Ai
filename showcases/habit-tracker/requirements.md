---
project: habit-tracker
version: 4
---

## REQ-1 · Create a habit with a name
- type: functional
- priority: must
- source: "I can add habits like \"read 20 minutes\" or \"go for a run\""

As a user I want to add a habit with a descriptive name so that I can track it.

**Acceptance**
- Submitting the name "read 20 minutes" on an empty list adds one habit named "read 20 minutes" to the habit list.
- Submitting the name "go for a run" when three habits already exist adds exactly one habit, so the list then contains four habits, and the new habit is named "go for a run".
- The newly created habit appears in the habit list immediately after submission, without restarting the app or reloading the page.
- A newly created habit shows a current streak of 0 and a longest streak of 0.

## REQ-2 · Validate and enforce unique habit names
- type: functional
- priority: must
- source: "Habit names must be unique, ignoring case and surrounding spaces."

The system shall accept a habit name only if, after trimming leading and trailing whitespace, it is not empty and no existing habit has the same name ignoring case and surrounding spaces; the trimmed value is what gets stored.

**Acceptance**
- Submitting the empty string "" as a habit name is rejected with a visible error message and the number of habits is unchanged.
- Submitting a name consisting only of spaces (for example "   ") is rejected with a visible error message and no habit is created.
- Submitting "  read 20 minutes  " creates a habit stored and displayed as "read 20 minutes".
- When a habit named "read 20 minutes" exists, submitting "Read 20 Minutes" is rejected with a visible error message and no new habit is created.
- When a habit named "read 20 minutes" exists, submitting "  READ 20 MINUTES  " is rejected with a visible error message and no new habit is created.
- When a habit named "read 20 minutes" exists, submitting "go for a run" creates the habit and the list then contains both habits.

## REQ-3 · Mark a habit done for today
- type: functional
- priority: must
- source: "tick them off for today"

As a user I want to tick a habit for the current day so that the day counts toward my streak; ticking a habit that is already ticked for today changes nothing (a day is either completed or not).

**Acceptance**
- For a habit with no completion recorded for today, ticking it records exactly one completion dated today and the habit is displayed as done for today.
- Ticking a habit that is already ticked for today leaves exactly one completion recorded for today, keeps the habit displayed as done, and leaves the current and longest streak values unchanged.
- After ticking a habit, the stored completion count for that habit and today's date is 1, not 2.

## REQ-4 · Define today using the HABITS_TIMEZONE environment variable
- type: functional
- priority: must
- source: "The time zone is configured only through the environment variable HABITS_TIMEZONE (default Europe/Zurich), read at start-up; there is no settings page and the user cannot change it in the app."

The system shall date each completion with the calendar date in the app time zone, read at start-up from the environment variable HABITS_TIMEZONE (default Europe/Zurich), with the day boundary at midnight in that zone; the browser's time zone shall not be used, the user cannot change the app time zone in the app, and a value that is not a valid IANA time zone name causes the app to refuse to start with an error message naming the invalid value.

**Acceptance**
- When HABITS_TIMEZONE is not set at start-up, the effective app time zone is Europe/Zurich.
- With HABITS_TIMEZONE set to Europe/Zurich and app-local time 2024-01-01 23:59, ticking a habit records a completion dated 2024-01-01.
- With HABITS_TIMEZONE set to Europe/Zurich and app-local time 2024-01-02 00:01, ticking a habit records a completion dated 2024-01-02.
- With HABITS_TIMEZONE set to America/New_York and app-local time 2024-01-01 20:00, ticking a habit records a completion dated 2024-01-01 even though the date is 2024-01-02 in Europe/Zurich.
- Changing the browser's time zone while HABITS_TIMEZONE remains Europe/Zurich does not change the date recorded for a tick made at the same app-local time.
- No page, control, or in-app action lets the user change the app time zone; the effective time zone depends only on the value of HABITS_TIMEZONE at start-up.
- Changing the value of HABITS_TIMEZONE takes effect only after restarting the app, and completion dates already stored are not rewritten.
- Starting the app with HABITS_TIMEZONE set to a value that is not a valid IANA time zone name (for example "Europe/Nowhere" or "UTC+2") fails: the process exits with a non-zero exit status and writes an error message containing the invalid value; no habit list page is served.
- Starting the app with HABITS_TIMEZONE set to the empty string fails with the same non-zero exit status and error message that contains the invalid (empty) value.

## REQ-5 · Show current streak per habit with a weekly joker
- type: functional
- priority: must
- source: "each habit may automatically use at most one joker in each calendar week starting Monday"

As a user I want to see, for each habit, the current streak: the length of the consecutive run of completed or joker-covered days ending on today if today is completed, or ending on yesterday if today is not completed. Today is evaluated as a missed day only after it has ended in the app time zone. In the app time zone from REQ-4, each habit may automatically use at most one joker per calendar week starting Monday. A joker covers a missed day only when that day immediately follows a completed or joker-covered day in the active streak; such a covered day counts in the streak's span and length. Missed days outside an active streak neither start a streak nor consume the week's joker. The first missed day inside the active streak in a Monday-start week is covered by that week's joker; a second missed day inside the active streak in the same week is not covered and breaks the streak. If there is no completed or covered day at the relevant end day, the current streak is 0. The joker is not stored, not user-selectable, and applies retroactively to all stored completion history.

**Acceptance**
- A habit completed today and on the two previous calendar days displays a current streak of 3.
- A habit completed yesterday and the two days before that, but not yet today, displays a current streak of 3.
- A habit whose only completion is today displays a current streak of 1.
- A habit that has never been completed displays a current streak of 0.
- A habit completed on 2024-01-01 and 2024-01-02 with no completion on 2024-01-03 displays a current streak of 3 at 2024-01-04 00:01 app time (2024-01-03 is the first missed day inside the active streak in the Monday-start week and is covered by the joker).
- For the habit in the previous case, if 2024-01-04 is also not completed, the displayed current streak is 0 at 2024-01-05 00:01 app time (second missed day inside the active streak in the same Monday-start week).
- A habit completed on 2024-01-01, with no completion on 2024-01-02 and 2024-01-03, displays a current streak of 0 at 2024-01-04 00:01 app time (2024-01-02 covered, 2024-01-03 is the second miss inside the active streak and breaks the streak).
- A habit completed on 2024-01-01, not completed on 2024-01-02, and completed on 2024-01-03 displays a current streak of 3 at 12:00 app time on 2024-01-03.
- A habit completed on 2024-01-07 (Sunday) and not completed on 2024-01-08 (Monday) displays a current streak of 2 at 2024-01-09 00:01 app time (2024-01-08 is the first missed day inside the active streak in the week starting Monday 2024-01-08 and is covered).
- A habit with no completion on 2024-01-01 (Monday), a completion on 2024-01-02 (Tuesday) and no completion on 2024-01-03 (Wednesday) displays a current streak of 2 at 2024-01-04 00:01 app time: the Monday miss lies outside any active streak and does not consume the week's joker, so Wednesday is the first missed day inside the active streak and is covered.
- A habit completed on 2024-01-05 and 2024-01-08, with no completion on 2024-01-06, 2024-01-07 or 2024-01-09, displays a current streak of 2 at 2024-01-10 00:01 app time (2024-01-06 covered by the joker of the week starting 2024-01-01; 2024-01-07 is the second miss and breaks; 2024-01-09 is covered by the new week's joker starting 2024-01-08).
- A habit completed only on 2024-01-02, with no completion on 2024-01-01, displays a current streak of 1 at 12:00 app time on 2024-01-02 (the joker cannot cover 2024-01-01 to start a streak).
- A habit never completed with no completion on 2024-01-01 and 2024-01-02 displays a current streak of 0 at 12:00 app time on 2024-01-03 (the joker cannot start a streak).
- At 23:59 app time on 2024-01-03, a habit completed on 2024-01-01 and 2024-01-02 but not on 2024-01-03 displays a current streak of 2; at 00:01 app time on 2024-01-04 it displays 3.
- The habit list provides no control or action to select, assign, skip, remove or otherwise manage a joker.

## REQ-6 · Show longest streak per habit with the weekly joker
- type: functional
- priority: must
- source: "the first missed day in a Monday-start week is covered by that week's joker and does not break the current or longest streak"

As a user I want to see the longest run of consecutive completed or joker-covered days ever recorded for each habit, using the joker rule defined in REQ-5. Covered days count in the streak span and length, a joker cannot start a streak, and the joker is applied retroactively to all stored completion history without being stored. A day is evaluated as a missed day for the longest streak only after it has ended in the app time zone; today, while still in progress, neither adds a covered day to nor breaks any streak.

**Acceptance**
- A habit completed on 2024-01-01, 2024-01-02 and 2024-01-03 displays a longest streak of 3.
- A habit that has never been completed displays a longest streak of 0.
- A habit with a single completion displays a longest streak of 1.
- For every habit, the displayed longest streak is greater than or equal to the displayed current streak.
- A habit completed on 2024-01-01 and 2024-01-03, with no completion on 2024-01-02, displays a longest streak of 3 at 2024-01-04 00:01 app time (2024-01-02 is covered by the joker).
- A habit completed on 2024-01-01, 2024-01-03 and 2024-01-05, with no completion on 2024-01-02 and 2024-01-04, displays a longest streak of 3 (2024-01-02 covered; 2024-01-04 is the second miss inside the active streak in the same Monday-start week).
- A habit completed on 2024-01-01 and 2024-01-02 with no completion on 2024-01-03 and 2024-01-04 displays a longest streak of 3 at 2024-01-05 00:01 app time (2024-01-03 covered; 2024-01-04 second miss), while its current streak is 0.
- A habit completed on 2024-01-06 (Saturday) and 2024-01-09 (Tuesday), with no completion on 2024-01-07 (Sunday) or 2024-01-08 (Monday), displays a longest streak of 4 (2024-01-07 covered by the joker of the week starting 2024-01-01, and 2024-01-08 covered by the new joker of the week starting 2024-01-08).
- A habit whose only completion is on 2024-01-02 displays a longest streak of 1; 2024-01-01 is not covered because no active streak precedes it.
- A habit completed on 2024-01-01 and 2024-01-02 with no completion on 2024-01-03 displays a longest streak of 2 at 23:59 app time on 2024-01-03, and a longest streak of 3 at 00:01 app time on 2024-01-04 (the not-yet-ended today is not evaluated as a missed or covered day).
- For completion history stored before the joker rule existed (completions on 2024-01-01 and 2024-01-03, no completion on 2024-01-02), the displayed longest streak is 3 without any migration, and the stored completion count for 2024-01-02 remains 0 (the joker is not stored).
- A habit never completed with no completion on 2024-01-01 and 2024-01-02 displays a longest streak of 0 (the joker cannot start a streak).

## REQ-7 · Persist habits and completions across server restarts and page reloads
- type: functional
- priority: must
- source: "My data should still be there after the app restarts."

The system shall store habits and daily completions in storage that survives both a server process restart and a browser reload, so that all data remains available afterwards.

**Acceptance**
- After creating a habit and ticking it for today, stopping and restarting the server process and then loading the app page shows the same habit, today's completion, current streak and longest streak.
- After creating a habit and ticking it for today, reloading the browser page (F5) shows the same habit, today's completion, current streak and longest streak.
- After creating a habit and ticking it for today, opening the app URL in a new browser session without restarting the server shows the same habit, today's completion, current streak and longest streak.
- After deleting a habit and restarting the server, the deleted habit and its completions are not shown.

## REQ-8 · Undo a tick made today
- type: functional
- priority: must
- source: "A tick made today can be undone today; past days cannot be changed."

As a user I want to undo a tick I made today so that I can correct an accidental completion; completions dated before today cannot be changed by any operation other than deleting the entire habit.

**Acceptance**
- After ticking a habit today, undoing it removes the completion for today and displays the habit as not done for today.
- After undoing today's tick, the stored completion count for that habit and today's date is 0.
- Undoing today's tick updates the displayed current and longest streak to values computed without today's completion.
- A completion dated yesterday cannot be undone via the tick/undo action: attempting to do so is rejected with a visible error and the completion remains stored.

## REQ-9 · Only allow ticking for today's date
- type: functional
- priority: must
- source: "No ticking of past dates."

The system shall allow completions to be recorded only for today's date in the app time zone; completions dated before today or after today are rejected.

**Acceptance**
- The habit list offers a tick action only for today's date.
- A request to record a completion dated yesterday is rejected with a visible error and no completion is stored.
- A request to record a completion dated tomorrow is rejected with a visible error and no completion is stored.
- The stored completion count for a habit remains unchanged when a request for a past or future date is rejected.

## REQ-10 · Delete a habit and its completions
- type: functional
- priority: must
- source: "Habits can be deleted (with their completions) but not renamed."

As a user I want to delete a habit so that it and all its completion records are removed from the app; deleting the habit is the only operation that may remove completions dated before today.

**Acceptance**
- Deleting a habit removes it from the habit list immediately.
- After deleting a habit, none of its completions remain in storage, including completions dated before today.
- After deleting a habit, creating a new habit with the same name shows a current streak of 0 and a longest streak of 0.
- Deleting one habit does not change the displayed current or longest streak of any other habit.
- After deleting a habit and reloading the page or restarting the server, the deleted habit and its completions are not shown.

## REQ-11 · Do not support renaming habits
- type: functional
- priority: must
- source: "but not renamed"

The system shall keep each habit's name fixed after creation; users cannot rename an existing habit.

**Acceptance**
- The habit list provides no control or action to edit an existing habit's name.
- A direct request to change an existing habit's name is rejected with a visible error and the stored name remains unchanged.
- After creating a habit named "read 20 minutes", ticking it, undoing today's tick, and reloading the page, its displayed and stored name remains "read 20 minutes".

## CON-2 · Single user with no login
- type: constraint
- priority: must
- source: "Single user, no login."

The app shall support exactly one user and shall not require authentication or a login step.

**Acceptance**
- Opening the app URL shows the habit list without a login screen.
- The same habit list is shown in a new browser session without logging in.
- No user account, login, or logout controls are present.

## CON-1 · Deliver as a browser-based web app
- type: constraint
- priority: must
- source: "the app runs in any current desktop browser; do not list specific browsers."

The Habit Tracker shall be delivered as a web application that the user opens in any current desktop browser, where current means the latest stable release of a major desktop browser; specific browser names and versions shall not be listed.

**Acceptance**
- Opening the app URL in the latest stable release of a major desktop browser loads the habit list page with the list of existing habits visible.
- No desktop installation step is required beyond opening the URL in a current desktop browser.
