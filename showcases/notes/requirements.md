---
project: notes-1202-0919
version: 2
---

## REQ-1 · Create a note with title, text and one or more tags
- type: functional
- priority: must
- source: "I can write a note with a title, a text and one or more tags"

As the note owner I want to write a note consisting of a title, a text body and one or more tags so that I can capture and later find my notes. The cases covered here use a non-empty title, a non-empty text and tags given in one fixed spelling; empty title/text, length limits and tag case handling are listed as open questions.

**Acceptance**
- Submitting title "Groceries", text "Milk, bread", tags ["home", "errands"] creates exactly one new note and shows it in the note list with that title, text and both tags.
- The title, text and every tag entered are stored unchanged and returned unchanged when the note is displayed after a page reload.
- A note with tags ["work"] (exactly one tag) is accepted; a note with tags ["a", "b", "c"] stores all three tags.
- The note count in the unfiltered list increases by exactly one per successful submission (three submissions give three new notes).

## REQ-2 · Reject note creation without a tag
- type: functional
- priority: must
- source: "one or more tags"

A note must have at least one tag, so submitting a note with an empty tag list is refused and no note is stored.

**Acceptance**
- Submitting title "Idea", text "Something", tags [] shows a validation message and leaves the note count unchanged.
- After such a rejected submission the note list contains no note with title "Idea".

## REQ-3 · List all notes with pinned notes first, newest first within each group
- type: functional
- priority: must
- source: "see all notes newest first"

As the note owner I want the note list to show every note with pinned notes before unpinned notes, and within each of those two groups ordered from newest to oldest, so that my most important and most recent notes are visible first. Notes created within the same second are ordered by creation order, the most recently created one first, within their group.

**Acceptance**
- With no pinned notes, after creating notes A, then B, then C one after the other, the list shows C, B, A in that order.
- When A, B and C are created in immediate succession (all within the same second) and none is pinned, the list still shows C, B, A.
- If only B is pinned, the list shows B first, followed by C, A in that order.
- Every stored note appears exactly once in the unfiltered list (no note is missing and none is duplicated), whether pinned or not.

## REQ-4 · Filter the note list by a single tag
- type: functional
- priority: must
- source: "filter the list by a tag"

As the note owner I want to filter the list by one tag so that I only see notes carrying that tag, with pinned matching notes listed before unpinned matching notes and newest-first ordering applied inside each of those groups. Filtering matches notes that carry exactly the tag string selected in the filter, as it is spelled on the notes used in the acceptance cases.

**Acceptance**
- With notes tagged ["work"], ["work", "urgent"] and ["home"], selecting tag "work" returns exactly the first two notes.
- If the note tagged ["work", "urgent"] is pinned and the note tagged ["work"] is not, selecting tag "work" lists the pinned ["work", "urgent"] note before the unpinned ["work"] note.
- Within the pinned group and within the unpinned group the filtered result keeps the newest-first ordering, including the same-second tie-break.
- Selecting tag "private" when no note has it returns an empty result and an explicit empty-state message instead of an error.
- Clearing the tag filter restores the full unfiltered list in the order defined for the unfiltered list (pinned notes first, newest first within each group).

## REQ-5 · Delete a note
- type: functional
- priority: must
- source: "delete a note"

As the note owner I want to delete a note so that notes I no longer need are removed permanently.

**Acceptance**
- Deleting note B removes it from the note list immediately; notes A and C remain.
- After deleting B and reloading the page, note B is still absent.
- Deleting the last remaining note leaves an empty list and the note is not restored after the app is stopped and started again.

## REQ-6 · Notes persist across app restarts
- type: functional
- priority: must
- source: "My notes should still be there after the app restarts."

As the note owner I want my notes to survive an application restart so that I do not lose data when the app is stopped and started again. "Restart" here means terminating the application (its server process) and starting it again; a browser page reload alone is not a restart, but it must also never lose notes.

**Acceptance**
- Notes created in a session are all present, with identical title, text and tags, after the application process is terminated and started again.
- A note deleted before the restart is still absent after the restart.
- Reloading the page in the browser leaves the note list unchanged (same notes, same content, same order).
- Stopping and starting the application without performing any note action does not change the set of notes.
- After a restart the note list is shown in newest-first order with the same-second tie-break applied.

## CON-1 · Single-user web app used in a browser
- type: constraint
- priority: must
- source: "A small web app for my notes."

The solution is a small web application used by one person in a browser; user accounts, login and sharing between users are out of scope.

**Acceptance**
- All note features (create, list, filter by tag, delete) are reachable from the browser UI without any login or account-creation step.
- The application provides no user account, role or sharing functionality.

## REQ-7 · Pin notes and show pinned notes first
- type: functional
- priority: must
- source: "Pin notes and show pinned notes first"

As the note owner I want to pin a note so that it stays at the top of the list, and to unpin it later so that it returns to its normal position. Pinned notes are shown before unpinned notes, and within the pinned group and within the unpinned group the existing newest-first ordering (creation time, then creation sequence) applies.

**Acceptance**
- A note shows a pin control in the browser UI; activating it marks the note as pinned and the note is displayed with a visible pin indicator whose accessible label is "Pinned".
- The same note shows an unpin control while it is pinned; activating it clears the pinned state and the "Pinned" indicator is no longer displayed.
- With notes A, B and C created in that order and only A pinned, the unfiltered list shows A first, then C, then B.
- With A and C pinned (C created after A) and B unpinned, the unfiltered list shows C, A, B.
- With notes W, X, Y and Z created in immediate succession (all within the same second), and W, X and Z pinned while Y is unpinned, the unfiltered list shows Z, X, W, then Y, so the creation-sequence tie-break orders the pinned group newest first.
- A pinned note is still pinned after a browser page reload, and still pinned after the application process is terminated and started again, with the "Pinned" indicator shown in both cases.
- Unpinning note C from the state "C and A pinned, B unpinned" results in the unfiltered list A, C, B, i.e. C returns to its newest-first position among the unpinned notes.
- With notes tagged ["work"], ["work", "urgent"] and ["home"], where ["work"] is pinned, selecting tag "work" lists the pinned ["work"] note before the unpinned ["work", "urgent"] note; the result contains exactly those two notes.
- Deleting a pinned note removes it from the pinned group immediately, it is absent from the unfiltered list, and it is still absent after a page reload and after an application restart.

## Open questions
- Must the title and the text be non-empty, or may a note have an empty title or empty text? Are there maximum lengths for title, text and tag?
- Are tags case-sensitive, and are duplicate tags on one note (e.g. ["Work", "work"]) merged or stored twice?
- Can the tag filter combine several tags (and if so, AND or OR), or only ever one tag at a time?
- Should notes be editable after creation, and should deleting a note ask for confirmation?
- Is pin/unpin available while a tag filter is active?
- Is there a limit on how many notes can be pinned at once?
