# Test acceptance · group_chat

## TST-1 · Blank group name is rejected and no group is created

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.create_group(user_id, '   ') and then '\t\n'
- Expected: Both calls return None, an error is signalled to the caller, and no group is added: the group overview still lists exactly the groups that existed before the attempt.

## TST-10 · Message is stored before it is published to subscribers

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.send_message(user_id, group_id, 'hi')
- Expected: The message passed to the hub is the stored message and carries a server id and timestamp, so subscribers only ever receive persisted messages and live delivery shares message identity with history.

## TST-11 · Sending a message rejects blank text and stores nothing

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.send_message with '', '   ' and '\n\t' and then read the group history
- Expected: Each call returns None with a validation hint available to the caller and the group history stays empty, so nothing is stored or published.

## TST-12 · Message text longer than 2000 characters is rejected

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.send_message with the 2001 character text and then with the 2000 character text
- Expected: The 2001 character text returns None and stores nothing; the 2000 character text is accepted and stored, so the accepted range is 1-2000 characters.

## TST-13 · Stored message carries sender name, sign-up language and server timestamp

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.send_message(user_id, group_id, 'Hallo zusammen') and inspect the returned Message
- Expected: The stored message carries the sender's display name, the sender's sign-up language as source language without any detection step, the submitted original text and a server-assigned timestamp.

## TST-14 · Controllers report no translation when the provider fails

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.translate_message(message_id, reader_id)
- Expected: The call yields no translated text (None) and does not raise, so the already displayed original text stays visible and no error dialog is required.

## TST-15 · Translation request uses the stored reader language as target

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_messages.py`
- Action: Call ChatController.translate_message(message_id, reader_id) and inspect the stub provider's recorded arguments
- Expected: The provider is called with the message original text, the sender's sign-up language as source and the reader's sign-up language as target, with no language-detection call and no reader action.

## TST-16 · Resuming with a known user id restores the same identity

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_session.py`
- Action: Call ChatController.resume_session(user_id) with the stored user id
- Expected: The resumed user has the same id, name 'Mia' and language 'en', so a returning session keeps the sign-up identity and the same translation target without signing up again.

## TST-17 · Resuming with an unknown user id reports no session

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_session.py`
- Action: Call ChatController.resume_session(4711)
- Expected: The call returns None so the sign-up form is shown again instead of resuming a non-existent identity.

## TST-18 · Successful sign-up turns the visitor into a signed-in user with the chosen language

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Call ChatController.sign_up('Jonas', 'de')
- Expected: A user is created with a server-assigned unique id, the stored display name 'Jonas' and the chosen language 'de', so the chat can open with that identity.

## TST-19 · Whitespace-only name is rejected and creates no user

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Call ChatController.sign_up('', 'en') and ChatController.sign_up('   ', 'en')
- Expected: Both calls return None and remain rejected with an error signalled to the caller; no user is stored for either attempt.

## TST-2 · Group name longer than 50 characters is rejected

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.create_group(user_id, name_51_chars) and then with a 50 character name
- Expected: The 51 character name returns None and creates no group; the 50 character name creates the group, so only names of 1-50 characters are accepted.

## TST-20 · Missing or unoffered language is rejected

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Call ChatController.sign_up('Nina', '') and ChatController.sign_up('Nina', 'xx')
- Expected: Both attempts return None and no user is created, because a language from the offered list is required for sign-up.

## TST-21 · Name longer than 50 characters is rejected

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Call ChatController.sign_up with a 51 character name and then with a 50 character name, both with language 'en'
- Expected: The 51 character name returns None and creates no user; the 50 character name creates a user, so accepted names are 1-50 characters.

## TST-22 · Stored language is kept unchanged for the user

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Sign up with name '  Sara  ' and language 'fr', then resume the session by the returned id
- Expected: The stored display name has surrounding whitespace removed and the language remains 'fr' on resume, so the sign-up language is the fixed target language for the user's reading.

## TST-23 · Two visitors with the same display name receive distinct user ids

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_signup.py`
- Action: Sign up two users both named 'Alex' with language 'en' and compare the returned user ids
- Expected: Both sign-ups succeed, the two user ids differ and each id resolves to its own stored user, so identical display names are treated as different users.

## TST-24 · Group repository assigns an id and returns the stored group

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_group_repository.py`
- Action: Call GroupRepository.add(group) and then GroupRepository.get on the returned id
- Expected: add returns the persisted group with a server-assigned id and get returns a group with the same id and name.

## TST-25 · Listing groups returns every stored group

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_group_repository.py`
- Action: Call GroupRepository.list_all()
- Expected: All three stored groups are returned, so the overview source contains every existing group and per-user filtering happens above the repository.

## TST-26 · Adding a message assigns a server id and server timestamp

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_message_repository.py`
- Action: Call MessageRepository.add(message) and inspect the returned Message
- Expected: The returned message has a server-assigned positive id and the controlled server timestamp from the fake clock, so the caller receives the persisted entity.

## TST-27 · Group history is ordered by created_at then id for identical timestamps

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_message_repository.py`
- Action: Call MessageRepository.list_by_group(7) twice and compare the returned id sequences
- Expected: Both reads return all three messages with identical timestamps in the same fixed order determined by the id tie-break, each message exactly once, so all readers see one deterministic order.

## TST-28 · Stored messages survive reopening the storage on the same database file

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_message_repository.py`
- Action: Discard the repository instance, construct a new MessageRepository against the same database file and call list_by_group(3)
- Expected: Both previously stored messages are still returned in chronological order after the restart, so no stored message is lost.

## TST-29 · Publishing delivers only to subscribers of that group

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_realtime_hub.py`
- Action: Call RealtimeHub.publish(message) and inspect which users were delivered the message
- Expected: Users 1 and 2, who have group 5 open, receive the message; user 3, who has another group open, receives nothing, so delivery is limited to subscribers of the open group.

## TST-3 · Create a group returns a reachable group with empty history

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.create_group(user_id, 'Team') and then ChatController.open_group(user_id, group.id) and ChatController.list_groups(user_id)
- Expected: create_group returns a persisted Group for a 1-50 character name; the new group appears in the creator's group overview and opening it returns an empty message history.

## TST-30 · Publishing to a group without subscribers delivers to nobody

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_realtime_hub.py`
- Action: Call RealtimeHub.publish(message_for_group_9)
- Expected: No subscriber receives the message, because no notification or delivery is required for groups whose conversation view is not open.

## TST-31 · Unsubscribing stops later live delivery for that user

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_realtime_hub.py`
- Action: Call RealtimeHub.publish(message)
- Expected: Only user 2 receives the message after user 1 unsubscribed, so a user who has left stops receiving that group's messages while other users continue unchanged.

## TST-32 · External adapter sends the translation request to the configured endpoint with credentials

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_translation_client.py`
- Action: Call TranslationClient.translate('Hallo', 'de', 'en')
- Expected: Exactly one request is sent to the configured external endpoint carrying the API credentials server-side and the text with source 'de' and target 'en'; the returned translated text is passed back.

## TST-33 · External adapter returns no translation on API error

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_translation_client.py`
- Action: Call TranslationClient.translate('Hallo', 'de', 'fr') for both stubbed outcomes
- Expected: Both calls yield no translated text (None) instead of raising, so the caller can keep the original text visible.

## TST-34 · Successful translations are cached per message and target language

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_translation_service.py`
- Action: Call TranslationService.translate_message(message, 'en') twice and once with target 'fr'
- Expected: The first two calls with the same target reuse the cached translation (provider invoked once) and return the same text; the French target triggers its own translation, so repeated readers see the translation without extra external calls.

## TST-35 · Toggling between languages returns None on provider failure

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_translation_service.py`
- Action: Call TranslationService.translate_message(message, 'en')
- Expected: The service returns None on provider failure so the caller keeps the original text permanently without an error dialog.

## TST-36 · Translation service uses the message source language without detection

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_translation_service.py`
- Action: Call TranslationService.translate_message(message, 'en') and inspect the recorded provider arguments
- Expected: The provider receives the message text with source language 'de' taken from the stored message and target language 'en' taken from the reader, and no language detection step is performed.

## TST-37 · Leaving a group is recorded on the user and only for that user

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_user_repository.py`
- Action: Call UserRepository.mark_left(first_user_id, 42) and then fetch both users
- Expected: Only the first user's left_group_ids contains 42; the second user and any stored group or message remain untouched, so per-user state is keyed by the unique user id.

## TST-38 · Opening a group with 10,000 stored messages meets the history budget

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_delivery_flow.py`
- Action: Record the fake-clock time, call ChatController.open_group(reader_id, group_id) for the group with the largest history and record the fake-clock time afterwards
- Expected: The full stored history of the group is returned in chronological order and the fake-clock duration for opening it stays within 3.0 seconds.

## TST-39 · Live delivery reaches every reader with the group open exactly once

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_delivery_flow.py`
- Action: User A sends one message through ChatController.send_message and the hub deliveries for both subscribers are collected
- Expected: Each subscriber receives the stored message exactly once, identified by the same server message id, without any page reload request.

## TST-4 · Leaving a listed group records the left group and unsubscribes the user

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.leave_group(user_id, group_id) and then publish a newly sent message to that group
- Expected: leave_group returns True, the group id is recorded in the user's left_group_ids, and after leaving no further message is delivered to that user's subscription for the group.

## TST-40 · 50 users across 20 groups get every message exactly once

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_delivery_flow.py`
- Action: Send the prepared messages through ChatController.send_message and collect the deliveries per (group, user)
- Expected: Every sent message is stored and delivered exactly once to every reader with that group open, with no loss and no duplicates across 50 concurrent users and 20 groups.

## TST-41 · Original text is displayed within the two second delivery target

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_delivery_flow.py`
- Action: User A sends twenty messages; for each message record the fake-clock timestamp at send and at the hub delivery to user B
- Expected: For at least 95% of the messages the original text reaches the subscribed reader within 2.0 fake seconds after sending, before any translation exists.

## TST-42 · Two messages in the same second both persist and are shown once in a fixed order

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_delivery_flow.py`
- Action: Send one message from each user within the frozen clock second and then read the group history and the collected live deliveries
- Expected: Both messages are persisted and appear exactly once each in a fixed order shared by history and live delivery, determined by the timestamp then id tie-break.

## TST-43 · Leaving hides the group and stops delivery only for the leaving user

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_group_flow.py`
- Action: User A leaves the group, then user B sends a new message to the group, then read list_groups, open_group and the collected deliveries for both users
- Expected: The group disappears from user A's overview and cannot be opened by user A, no new message is delivered to user A, while user B still lists the group, keeps the full history and receives the new message.

## TST-44 · Users who have not left keep unchanged group, message and delivery behaviour

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_group_flow.py`
- Action: User B creates a third group and sends a message to the first group, then the overview, history and deliveries of users B and C are read
- Expected: Groups, stored messages and live delivery for users B and C remain exactly as before, including the group user A left, which still lists and delivers for them.

## TST-45 · Sign-up, group creation and messaging work together with persisted history

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_group_flow.py`
- Action: Create a group, send two messages to it and reopen the group through ChatController.open_group
- Expected: The new group is reachable and empty at first, then contains both sent messages in chronological order with sender name and original text when reopened.

## TST-46 · Resuming after a reload keeps the same identity and translation language

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_session_persistence.py`
- Action: Resume the reader's session by the stored user id and then request the translation of that message for the resumed user
- Expected: The resumed user has the same id, name and language, and the translation request still uses 'fr' as target language, so a reload does not change identity or translation target.

## TST-47 · Conversation stays usable while a translation is pending

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_translation_flow.py`
- Action: Open the group, record the originally returned message texts, then request translations through the controller using the fake clock
- Expected: The group history is returned with the original texts before any translation completes and the view remains usable, with the translated text replacing the original in the same message entry afterwards.

## TST-48 · German message is translated per reader while the sender keeps the original

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_translation_flow.py`
- Action: Request the translation of that message for the German sender, the English reader and the French reader
- Expected: The English reader receives the English text, the French reader the French text, and the German sender's view keeps the original German text; no reader triggered the translation manually.

## TST-49 · No translation is shown when the provider fails so the original text remains

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_translation_flow.py`
- Action: Request the translation of the message for the reader and then reopen the group
- Expected: No translated text is returned or displayed, the original text remains visible for that message and no error dialog or blocking state occurs.

## TST-5 · Leaving a group that is not listed changes nothing and returns false

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.leave_group again for the already-left group and for the non-existent group id
- Expected: Both calls return False and the user's left set, the group overview and the group itself are unchanged.

## TST-50 · Ninety percent of translations are available within three seconds

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_translation_flow.py`
- Action: Request the translation of each of the ten messages for the reader, measuring elapsed fake-clock time per message
- Expected: At least 90% of the messages have the translated text available within 3.0 fake seconds of the send, and every measured duration stays within the bounded target.

## TST-51 · Creating a group with a blank name shows an error over HTTP

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/groups' with name '   ' using follow_redirects disabled
- Expected: The submission is answered with an error response that shows the group-name validation message, and no new group entry appears in the returned overview.

## TST-52 · Blank message text is rejected over HTTP with a validation hint

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/groups/{group_id}/messages' with text '   ' using follow_redirects disabled and then GET '/groups/{group_id}'
- Expected: The submission is answered with a redirect carrying a validation hint and the conversation view still contains no message, so nothing was sent.

## TST-53 · Sign-up page is reachable over HTTP without installation

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: Request GET '/' and inspect the returned HTML and status; then POST '/signup' with follow_redirects disabled
- Expected: The sign-up page is served with status 200 by URL alone, the form offers a display name field and language choices only, and a valid POST answers with a 303 redirect to the group overview.

## TST-54 · Conversation view serves the stored history in chronological order

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: GET '/groups/{group_id}' with the session cookie and parse the rendered message entries
- Expected: The conversation page shows both messages in the order they were sent, with sender name and text, for a returning request after the earlier posts.

## TST-55 · Live event endpoint streams originals then translations to the open group

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: Open GET '/groups/{group_id}/events' and read the first streamed events, then close the stream
- Expected: The response uses the text/event-stream media type and emits the stored message in its original text first as a message event, followed by a translation event carrying the reader's translated text for the same message id.

## TST-56 · Group overview lists groups by name and hides groups the user left

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/groups/{alpha_id}/leave' with follow_redirects disabled and then GET '/groups' with the same session cookie
- Expected: The overview page lists 'Beta' by name and no longer lists 'Alpha', and a repeated GET with the same cookie shows the same absence, so the left group is not rendered for this user.

## TST-57 · Posting a message redirects back to the open conversation

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/groups/{group_id}/messages' with text 'hello team' using follow_redirects disabled
- Expected: The POST answers with a 303 redirect to the group's conversation view, so the sender is returned to the group view where the message is shown.

## TST-58 · Invalid sign-up submission shows an error and creates no user

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/signup' with an empty name and with a whitespace-only name, using follow_redirects disabled
- Expected: Each invalid submission answers with an error response that shows a validation message instead of the chat, and no session cookie identifying a created user is returned.

## TST-59 · Sign-up page contains no password or e-mail verification field

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: Request GET '/' and inspect the rendered form fields
- Expected: The form contains a display name input and language options only, with no password, e-mail or verification field.

## TST-6 · Group overview excludes only the groups the user has left

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.list_groups for user A and for user B
- Expected: User A's overview lists only 'Beta'; user B's overview still lists both 'Alpha' and 'Beta', so leaving affects only the leaving user's visibility.

## TST-60 · Successful sign-up sets the resume cookie for the assigned user id

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: POST '/signup' with a valid name and language, then GET '/groups' with the resulting cookies
- Expected: The sign-up response sets a persistent cookie carrying the server-assigned user id, and the next request using that cookie opens the chat as the same signed-in user with the same target language.

## TST-61 · Translation API credentials are never included in browser responses

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: GET '/', GET '/groups' and GET '/groups/{group_id}' and scan the full response bodies and headers for the sentinel key and the configured endpoint credentials
- Expected: None of the served pages, scripts or headers contains the translation API credentials, which stay in server configuration only.

## TST-62 · Two users share one group and each reads in their own language

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_end_to_end_chat.py`
- Action: Fetch the group overview and the conversation view for the English-speaking user and for the German-speaking user
- Expected: The group created by one user is visible to the other without any join step, and the English reader's history shows the English translation while the German reader keeps the original German text.

## TST-63 · Cross-browser usability in current Chrome and Firefox

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_checklist.md`
- Action: In each browser, sign up with name and language, create a group, send a message and read the conversation
- Expected: Sign-up, group creation, sending and reading messages are all usable in both current Chrome and Firefox with no installation or plugin.
- Manual reason: The approved dependencies contain no browser-automation package, so rendering, layout and interaction in real Chrome and Firefox windows cannot be exercised by an automated test.

## TST-64 · Identity is retained after closing and reopening the browser

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_checklist.md`
- Arrange: Start the application locally. In a fresh browser profile, sign up with a name and language, create two groups, leave one of them, and note the remaining group; close the browser completely.
- Action: Reopen the same browser profile, navigate to the chat URL and open the group overview.
- Expected: The user is recognised with the same name and language without signing up again, the group that was left is still absent from the overview while the other group is listed, and the same user id is reused in the same browser profile so per-user state such as left groups still applies.
- Manual reason: Browser restart and profile-level cookie persistence are properties of a real browser process and cannot be reproduced without a browser-automation package, which is not an approved dependency.

## TST-65 · New messages appear in the open conversation without a page reload

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_checklist.md`
- Arrange: Run the application locally. Create one group to be observed and a second group that will remain unopened. Sign in as two different users in two browser windows and open the first group's conversation view in both windows as the two different signed-in users; do not reload either window.
- Action: Send a message in the first group from one window, observe the other window's open conversation for that group, and check that no notification appears for the unopened second group.
- Expected: The message appears in the other user's open conversation without any page reload or manual refresh, and no notification appears for groups whose conversation view is not open.
- Manual reason: Observing that the DOM updates live in an open browser conversation requires a real browser session; no browser-automation package is an approved dependency, so only the server-side event contract is automated.

## TST-66 · Translation replaces the original text in place without duplicating the message

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/manual_checklist.md`
- Arrange: Run the application locally with a working external translation configuration. Open a group as an English-speaking reader in one browser window while a German-speaking sender posts from another window.
- Action: Observe the reader's open conversation while the translation arrives.
- Expected: The message is first shown in the original German text, then the translation replaces it in the same place in the conversation, and the message appears exactly once rather than twice.
- Manual reason: In-place replacement of a rendered message entry is a browser DOM behaviour that cannot be verified without a real browser and no browser-automation package is approved.

## TST-67 · Stored history survives a server restart

- Level: `acceptance`
- Mode: `automated`
- Target: `tests/acceptance/test_acceptance_behaviour.py`
- Action: Stop the app, rebuild a fresh app instance and controller against the same database file, and request GET '/groups/{group_id}' again with the same session cookie
- Expected: All previously sent messages are still served in chronological order after the server restart, so no stored message is lost.

## TST-68 · No password, e-mail or verification step is needed to use chat features

- Level: `acceptance`
- Mode: `automated`
- Target: `tests/acceptance/test_acceptance_behaviour.py`
- Action: Sign up with only a name and a language, create a group and post a message using only the session cookie from sign-up
- Expected: Sign-up, group creation and message posting all succeed without any password, e-mail or verification input, so the whole chat is usable with name and language alone.

## TST-69 · Translation failure keeps the original text permanently without blocking the view

- Level: `acceptance`
- Mode: `automated`
- Target: `tests/acceptance/test_acceptance_behaviour.py`
- Action: Open GET '/groups/{group_id}/events', advance the fake clock past the 5 second translation limit and read the streamed events for the message
- Expected: The original text is delivered and remains visible permanently for that message, no translated replacement is emitted and no error dialog or blocking state is produced in the conversation stream.

## TST-7 · Every existing group is listed for a user who has not left anything

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.list_groups for the third user who created no group
- Expected: The third user's overview lists both groups created by other users, by name, without any join or invitation step.

## TST-8 · Opening a group the user has left is refused

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.open_group(user_id, group_id) after leaving and, separately, after a new message is sent to the group
- Expected: open_group returns None for the left group, so no message content, including messages sent after leaving, is shown to the leaving user.

## TST-9 · Opening a group returns its stored history in chronological order

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/test_chat_controller_groups.py`
- Action: Call ChatController.open_group(user_id, group_id)
- Expected: The returned list contains all three stored messages ordered by server timestamp, each message exactly once, carrying the sender name and original text.
