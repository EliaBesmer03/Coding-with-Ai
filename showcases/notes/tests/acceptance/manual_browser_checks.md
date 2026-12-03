# Test acceptance · notes_app

## TST-1 · Controller turns empty-tag rejection into a validation message and leaves the list unchanged

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_controller.py`
- Action: Call NoteController(fake_service).create_note('Idea', 'Something', []).
- Expected: The controller catches the ValueError and returns the validation message text; the existing note list is left unchanged.

## TST-10 · A rejected creation shows a validation message and leaves the count unchanged

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.create_note('Idea', 'Something', []) and then controller.show_notes(None).
- Expected: The controller reports a validation message, the note count is unchanged, and no note with title 'Idea' is present.

## TST-11 · A deleted note disappears immediately from the controller list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.delete_note(B_id) and then controller.show_notes(None).
- Expected: The refreshed list contains A and C, and note B is absent immediately after the delete action.

## TST-12 · Controller pin and unpin return a pinned-first ordered list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Pin A and inspect the list, then pin C and inspect the list, then unpin C and inspect the list again.
- Expected: After pinning A the list is A, C, B; after pinning C the pinned group lists C before A; unpinning C yields A, C, B again with C no longer pinned.

## TST-13 · Unfiltered controller list is newest first

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.show_notes(None).
- Expected: The list shows C, B, A in that order.

## TST-14 · Controller tag filter returns exact matches and an empty list for an unknown tag

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.show_notes('work') and then controller.show_notes('private').
- Expected: The 'work' filter returns exactly the two notes carrying 'work'; the unknown 'private' filter returns an empty result without raising an error.

## TST-15 · Repository add returns the stored note with identity and sequence and round-trips unchanged

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_repository.py`
- Action: Add both notes through NoteRepository.add, then construct a new NoteRepository over the same file and call list_all.
- Expected: Each add returns the stored note with a distinct id and an increasing sequence, and after reopening the store both notes are present with title, text, tags and creation time unchanged and pinned false.

## TST-16 · Repository delete persists the removal to disk

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_repository.py`
- Action: Call repository.delete(B_id), then construct a new repository over the same file and call list_all.
- Expected: The reopened repository contains A and C and does not contain B.

## TST-17 · Missing persisted pinned values default to false

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_repository.py`
- Action: Construct NoteRepository over that file and call list_all.
- Expected: The loaded note has its pinned flag set to false.

## TST-18 · Repository tag query matches exact tag strings only

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_repository.py`
- Action: Call repository.list_by_tag('work').
- Expected: Exactly the two notes carrying 'work' are returned, and the note tagged only ['home'] is not returned.

## TST-19 · Repository set_pinned persists the pinned flag

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_repository.py`
- Action: Call repository.set_pinned(id, True), then construct a new repository over the same file and call list_all.
- Expected: The reloaded note has pinned set to true.

## TST-2 · Delete delegates to the service and refreshes the list

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_controller.py`
- Action: Call NoteController(fake_service).delete_note(2).
- Expected: The controller calls service.delete_note(2) and then queries the service for the freshly ordered note list; no confirmation step is requested.

## TST-20 · Create note accepts a single tag and multiple tags unchanged

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Create one note with tags ['work'] and one note with tags ['a','b','c'], then list all stored notes.
- Expected: The single-tag note is accepted carrying ['work'], and the three-tag note stores all three tags exactly as submitted.

## TST-21 · Empty-tag creation raises and stores nothing

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.create_note('Idea', 'Something', []) and then list all stored notes.
- Expected: An error requiring at least one tag is raised, the stored note list stays empty, and no note with title 'Idea' exists.

## TST-22 · Each successful creation increases the note count by exactly one

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Create three valid notes in succession and list all notes after the third creation.
- Expected: The unfiltered list contains exactly three notes, one more per successful submission.

## TST-23 · Created note fields are stored and returned unchanged after reopening the store

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Create 'Groceries' with text 'Milk, bread' and tags ['home','errands'], then construct a new repository and service over the same file and list all notes.
- Expected: After reopening the store the note still has title 'Groceries', text 'Milk, bread' and tags ['home','errands'] unchanged.

## TST-24 · Deleting the last note leaves an empty list that stays empty after reopening

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Delete the note, then construct a new repository and service over the same file and list all notes.
- Expected: The reloaded note list is empty and the deleted note is not restored.

## TST-25 · Deleting a note removes it from the service list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.delete_note(B_id) and then service.list_notes().
- Expected: The resulting list contains A and C, with B absent.

## TST-26 · A deleted pinned note stays absent after reopening the store

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Delete the pinned note, then construct new repository and service instances over the same file twice and list notes each time.
- Expected: The pinned note is absent from every list after deletion, including after re-instantiating the repository and service over the persisted file.

## TST-27 · Tag filter returns exact matches keeping newest-first order

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes_by_tag('work').
- Expected: Exactly the ['work'] and ['work','urgent'] notes are returned, with the later-created ['work','urgent'] note first because the same-second tie-break uses creation sequence.

## TST-28 · Tag filter lists pinned matching notes before unpinned matches

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes_by_tag('work').
- Expected: The result contains exactly those two notes and lists the pinned ['work','urgent'] note before the unpinned ['work'] note.

## TST-29 · Unknown tag filter returns an empty list without an error

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes_by_tag('private').
- Expected: The call returns an empty list and does not raise an error.

## TST-3 · Pin and unpin delegate to the service and refresh the list

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_controller.py`
- Action: Call NoteController(fake_service).pin_note(2) and then NoteController(fake_service).unpin_note(2).
- Expected: Pin calls service.pin_note(2), unpin calls service.unpin_note(2), and after each action the controller queries the freshly ordered list; no confirmation step is requested.

## TST-30 · Several pinned notes are shown newest first within the pinned group

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes().
- Expected: The unfiltered list shows C, A, B.

## TST-31 · Same-second notes are ordered newest first by creation sequence

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes().
- Expected: The list shows C, B, A even though all three notes share the same creation second.

## TST-32 · A single pinned note is shown first

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes().
- Expected: The unfiltered list shows B first, followed by C, A in that order.

## TST-33 · Every stored note appears exactly once in the unfiltered list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes().
- Expected: The list contains every stored note exactly once, with no note id missing and none duplicated.

## TST-34 · Pinned state survives reopening the store with a new service instance

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Construct a new repository and service over the same file and list notes, then repeat the re-instantiation and list again.
- Expected: The note remains pinned and appears ahead of unpinned notes after each re-instantiation of repository and service over the persisted file.

## TST-35 · Same-second pinned group uses the creation-sequence tie-break

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.list_notes().
- Expected: The unfiltered list shows Z, X, W, then Y.

## TST-36 · Unpinning returns the note to its newest-first unpinned position

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_service.py`
- Action: Call service.unpin_note(C_id) and then service.list_notes().
- Expected: The unfiltered list shows A, C, B, with C no longer pinned and back in its newest-first position among the unpinned notes.

## TST-37 · A rejected creation shows the validation message on the page

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application with at least one existing note.
- Action: Submit the create form with title 'Idea', text 'Something' and no tags.
- Expected: The page shows a validation message asking for at least one tag, the note count is unchanged, and no note titled 'Idea' appears.
- Manual reason: Reading the rendered validation text on the returned page needs a real browser; no browser-automation package is approved, so the controller-side message is covered by automated tests instead.

## TST-38 · After a restart the note list keeps pinned-first newest-first order including the tie-break

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application and create several notes as quickly as possible, including pinned and unpinned notes, then record the displayed order.
- Action: Stop and start the application, reopen the page and compare the order.
- Expected: The list again shows pinned notes first and, within each group, the most recently created note first, identical to the order before the restart.
- Manual reason: Requires observing the rendered list order before and after an actual process restart in a browser; no browser-automation package is approved and the ordering rule itself is covered by automated scenarios.

## TST-39 · All note features are reachable in the browser without login

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application and open the served page in a fresh browser profile with no prior session.
- Action: Create, list, filter by tag, pin, unpin and delete a note using only the page controls.
- Expected: Every action succeeds without any login or account-creation step being shown.
- Manual reason: Requires a real browser to navigate the rendered pages; no browser-automation package is among the approved dependencies (fastapi, uvicorn, jinja2, python-multipart).

## TST-4 · Note entity holds its fields and starts unpinned

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_entity.py`
- Action: Construct a Note with those values and read its public attributes.
- Expected: The note exposes the title, text, tag list, creation time, sequence and pinned flag unchanged, with pinned False as required for a newly created note.

## TST-40 · Filtering by a tag with no matches shows the empty-state message

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application and create notes that do not carry the tag 'private'.
- Action: Select the tag 'private' in the browser's tag filter.
- Expected: The page shows an explicit empty-state message rather than an error page.
- Manual reason: Displaying an explicit empty-state message instead of an error is a rendered-page behaviour that needs a real browser; no browser-automation package is approved.

## TST-41 · Notes survive termination and restart of the application process

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application, create notes A, B and C with distinct titles, texts and tags, and delete note B.
- Action: Terminate the application process, start it again with the same storage volume, and open the page.
- Expected: A and C are present with identical title, text and tags, and B is still absent.
- Manual reason: Stopping and starting the running server process is an environment-level operation outside the approved test dependencies; the persistence contract it exercises is covered by automated scenarios that re-instantiate the repository and service over the same storage file.

## TST-42 · Pin control shows the Pinned indicator with the accessible label

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application and create one note.
- Action: Activate the note's pin control in the browser.
- Expected: The note becomes pinned and is displayed with a visible pin indicator whose accessible label is 'Pinned'.
- Manual reason: The pin control and the accessible label 'Pinned' are rendered DOM/accessibility attributes that need a real browser; no browser-automation package is approved.

## TST-43 · Pinned note keeps showing the Pinned indicator after reload and restart

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application, create one note and pin it so the Pinned indicator is shown.
- Action: Reload the page, then stop and start the application and reopen the page.
- Expected: In both cases the note is still pinned and the 'Pinned' indicator is displayed.
- Manual reason: Observing the rendered 'Pinned' indicator after a browser reload and a process restart requires a real browser; pin persistence itself is covered by automated repository and service scenarios.

## TST-44 · Reloading the page leaves the note list unchanged

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application, create several notes including a pinned one, and record the displayed order and content.
- Action: Reload the page in the browser.
- Expected: The list shows the same notes with the same title, text, tags and pin states in the same order.
- Manual reason: A browser page reload is a real-browser interaction; reload-equivalent persistence is covered automatically by re-instantiating the repository and service, but the browser reload itself is not automatable with the approved dependencies.

## TST-45 · Restarting without any note action does not change the note set

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application, create several notes including a pinned one, and record the exact note set and order.
- Action: Stop the application without performing any note action, start it again, and open the page.
- Expected: The set of notes and their contents are exactly the same as before the restart.
- Manual reason: A process stop/start cycle on the running container is an environment-level operation outside the approved test dependencies.

## TST-46 · The application offers no account, role or sharing functionality

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application and open the served page.
- Action: Inspect every page and control available to the visitor.
- Expected: No user account, login, role or sharing feature is offered anywhere in the interface.
- Manual reason: Verifying the absence of account, role and sharing controls requires inspecting the rendered UI in a browser; no browser-automation package is approved.

## TST-47 · Unpin control clears the pinned state and removes the Pinned indicator

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_browser_checks.md`
- Arrange: Start the application, create one note, and pin it so the Pinned indicator is shown.
- Action: Activate the unpin control for that note.
- Expected: The pinned state is cleared and the 'Pinned' indicator is no longer displayed.
- Manual reason: The presence and removal of the rendered 'Pinned' indicator is a visual DOM state that requires a real browser; no browser-automation package is approved.

## TST-5 · Create note rejects an empty tag list before persistence

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_service_validation.py`
- Action: Call NoteService(fake_repository).create_note('Idea', 'Something', []).
- Expected: A ValueError reporting that at least one tag is required is raised, the repository add operation is never invoked, and nothing is stored.

## TST-6 · Tag-filtered service list orders pinned first and newest first within each group

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_service_validation.py`
- Action: Call NoteService(fake_repository).list_notes_by_tag('work').
- Expected: Matching pinned notes come before matching unpinned notes; within each group notes are ordered newest first by creation time and then by creation sequence.

## TST-7 · Unfiltered service list orders pinned first, then newest first

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_note_service_validation.py`
- Action: Call NoteService(fake_repository).list_notes().
- Expected: Notes are ordered pinned before unpinned, then by creation time newest first, then by creation sequence newest first, so same-second pinned notes appear in reverse creation order ahead of unpinned notes.

## TST-8 · Clearing a tag filter restores the full unfiltered order

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.show_notes('work') and then controller.show_notes(None).
- Expected: The filtered call returns only notes carrying 'work', and the unfiltered call restores every note in pinned-first, newest-first order.

## TST-9 · An accepted creation appears in the controller list

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_note_controller.py`
- Action: Call controller.create_note('Groceries', 'Milk, bread', ['home','errands']) and then controller.show_notes(None).
- Expected: Exactly one note is listed and it carries title 'Groceries', text 'Milk, bread' and both tags 'home' and 'errands'.
