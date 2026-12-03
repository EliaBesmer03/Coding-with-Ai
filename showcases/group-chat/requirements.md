---
project: group-chat-1202-1241
version: 2
---

## REQ-1 · Sign up with display name and preferred language
- type: functional
- priority: must
- source: "Users sign up with a name and pick their language"

As a visitor I want to sign up with a name and pick my language so that the chat knows who I am and which language to translate messages into for me.

**Acceptance**
- Submitting a name of 1–50 characters plus one language from the offered list creates a user and opens the chat.
- Submitting an empty or whitespace-only name, or no language, shows an error message and creates no user.
- The chosen language is stored with the user and is used as the target language for every message the user reads.

## REQ-2 · Name and language survive reload and browser restart
- type: functional
- priority: must

As a signed-up user I want my name and chosen language to be remembered by the browser so that I do not have to sign up again after a reload or browser restart.

**Acceptance**
- After a page reload in the same browser, the user is recognised without entering name and language again, and messages are still translated into the language chosen at sign-up.
- After closing and reopening the browser, the user is still recognised with the same name and language in the same browser profile.

## REQ-3 · Any signed-up user can create a group
- type: functional
- priority: must
- source: "groups are created by any user"

As a signed-in user I want to create a new group so that I can chat with other people in a dedicated conversation.

**Acceptance**
- A signed-in user can create a group by entering a group name of 1–50 characters; after creation the group is reachable from the creator's group overview.
- Creating a group with an empty or whitespace-only name shows an error and no group is created.
- The creating user can open the new group and it has an empty message history.

## REQ-10 · Stable unique user identity stored in the browser
- type: functional
- priority: must

As the system I need to tell users apart even when they choose the same display name, so that per-user state such as leaving a group applies only to the correct user.

**Acceptance**
- At sign-up the server assigns a user ID that is unique across all users; the browser stores this ID together with the name and language.
- Every request that reads or changes per-user state includes this user ID; two users with the same display name have different user IDs and are treated as different users.
- After a page reload or browser restart in the same browser profile, the same user ID is reused; leaving a group by one user with a given display name does not hide the group or stop delivery for another user with the same display name.

## REQ-11 · All existing groups are visible to every signed-in user who has not left them
- type: functional
- priority: must

As a signed-in user I want every group that exists to appear in my overview unless I have left it, so that I can find and chat with other users without an invitation or join step.

**Acceptance**
- When a signed-in user creates a group, it becomes visible in the group overview of every other signed-in user without any join or invitation action.
- A signed-in user who has not left any group sees every existing group in the group overview, including groups created by other users.
- A group remains visible to a user until that user leaves it (REQ-10); no other membership state exists in this scope.

## REQ-4 · Open a group from the group overview
- type: functional
- priority: must

As a signed-in user I want to select a group in the group overview so that I can read and take part in its conversation.

**Acceptance**
- The group overview lists, by name, exactly the groups that exist and that the signed-in user has not left; groups the user has left are not listed for that user.
- After a user leaves a group, that group disappears from that user's overview on the next render and stays absent after a page reload, while the overview of every other user still lists it unchanged.
- Clicking a group name in the overview opens that group's conversation view showing its message history in chronological order.
- While a group's conversation view is open, new messages sent to that group appear in the view without a page reload; no notification behaviour is required for groups whose conversation view is not open.

## REQ-5 · Send a text message to the open group
- type: functional
- priority: must

As a group member I want to post a text message so that the other members can read it.

**Acceptance**
- Submitting a non-empty text of 1–2000 characters adds the message to the group with the sender's name and a server timestamp.
- Submitting an empty or whitespace-only text sends nothing and shows a validation hint.
- The message appears in the sender's own conversation view immediately after sending.

## REQ-6 · Translate each message from the sender's language into the reader's language
- type: functional
- priority: must
- source: "several users write in their own language and every message is automatically translated into each reader's language"

As a reader I want each incoming message automatically translated from the language the sender picked at sign-up into the language I picked at sign-up, so that I can follow the conversation in my own language.

**Acceptance**
- The translation request for a message uses the sender's sign-up language as source language and the reader's sign-up language as target language; no language detection step is performed.
- A message written by a German-speaking user is shown to an English-speaking reader in English and to a French-speaking reader in French, while the sender keeps seeing the original German text.
- The translation happens automatically; the reader performs no manual action to get the translated text.

## REQ-7 · Messages are delivered in real time
- type: functional
- priority: must
- source: "A real-time group chat in the browser"

As a group member I want new messages to appear in my open conversation without reloading the page so that the chat feels live.

**Acceptance**
- When user A sends a message, it appears in the open conversation of user B without any page reload or manual refresh.
- For 95% of messages, delivery to other online members with the group open takes at most 2 seconds after sending.
- Messages in the conversation view are ordered chronologically by server timestamp; two messages sent at the same moment are both shown, each exactly once, in a fixed order that is identical for all readers of the group.

## REQ-8 · Show original text when translation fails, replace it when it succeeds
- type: functional
- priority: must
- source: "if the translation API fails, the original text is shown"

As a reader I want to see the original message immediately and the translation as soon as it is available, and to keep the original text if translation fails, so that I never miss a message.

**Acceptance**
- A new message is shown to the reader in its original text within the 2-second delivery target, before any translation exists.
- When the translation arrives, the translated text replaces the original text in the same place in the conversation view; the message is shown once, not twice.
- If the translation API returns an error or does not answer within 5 seconds, the message stays visible in its original text permanently and no error dialog blocks the conversation view.

## REQ-9 · Persist and show message history
- type: functional
- priority: must
- source: "history is kept"

As a group member I want to see all earlier messages of a group so that I can read the conversation up to now.

**Acceptance**
- After a page reload, all messages previously sent in the group are still displayed in chronological order.
- A user who opens a group for the first time sees all messages sent before, translated into the language chosen at sign-up.
- A restart of the server does not lose any stored messages.

## REQ-12 · Leave a group
- type: functional
- priority: must
- source: "Leave a group"

As a signed-in user I want to leave a group I can currently see so that it no longer appears in my overview and I stop receiving its messages; leaving affects only my own visibility and delivery, not other users, stored messages, or the group itself. Rejoining and deletion of past messages are out of scope unless separately requested.

**Acceptance**
- A signed-in user can leave any group that is currently listed in their group overview.
- After leaving, the group no longer appears in that user's group overview on the next render and remains absent after a page reload in the same browser profile.
- After leaving, new messages sent to that group are not delivered to or shown in the leaving user's conversation view for that group; the user sees no message content from that group after leaving.
- Users who have not left the group continue to see it in their overview, keep its full message history and receive its new messages exactly as before.
- Leaving removes only the leaving user's own visibility and delivery; it does not delete any stored messages, does not remove other users, does not change the group for anyone else, and rejoining a left group is not supported in this scope unless separately requested.

## CON-1 · Translation uses an external translation service
- type: constraint
- priority: must
- source: "using an external translation API"

Translations are obtained from an external translation API; no in-house translation engine is built.

**Acceptance**
- Every translation request is sent to the configured external translation API.
- The API credentials are read from configuration and are not shipped to the browser.

## CON-2 · Runs in the browser without installation
- type: constraint
- priority: must
- source: "A real-time group chat in the browser"

The chat is a web application used in a standard desktop browser; users install no client software.

**Acceptance**
- The chat is reachable by entering a URL in a browser and needs no installation or plugin.
- Sign-up, group creation, sending and reading messages are all usable in current versions of Chrome and Firefox.

## NFR-1 · Translation latency target
- type: non-functional
- priority: should

Translations must be available with a bounded delay so that readers do not wait noticeably for a message.

**Acceptance**
- For 90% of messages, the translated text is visible to the reader at most 3 seconds after the sender submitted the message; for 99% it is visible within 8 seconds.
- While a translation is pending, the conversation view stays usable: the reader can open groups and type a message, and messages in the original text are already displayed.

## NFR-2 · Support several concurrent users, groups and stored messages
- type: non-functional
- priority: should
- source: "several users write in their own language"

The chat must handle several users writing at the same time without losing or duplicating messages.

**Acceptance**
- With 50 simultaneously connected users across 20 groups, all messages sent within one minute are stored and delivered exactly once to every reader with the group open.
- With 10,000 stored messages in total, opening a group's history shows the messages within 3 seconds.
- Two messages sent to the same group in the same second both persist and are shown to all readers, each exactly once.

## CON-3 · No password-based accounts
- type: constraint
- priority: wont
- source: "Keep everything else as simple as possible."

Password or e-mail verification is out of scope; sign-up asks only for a name and a language, and the server assigns a user ID for per-user state.

**Acceptance**
- The sign-up form asks for a name and a language only; no password, e-mail or verification field exists.
- No password, e-mail or verification step is required to sign in or to use any chat feature.

## Open questions
- Can a user change the preferred language after sign-up, or is it fixed until the stored sign-up is cleared?
- Should a member be notified of or receive new messages while the group's conversation view is not open (e.g. unread badge), or is delivery limited to the open conversation as specified?
- Which translation API and which set of languages must be supported?
- What happens when the source language equals the target language: is the API still called and the result shown?
- Is there a maximum number of users per group or of groups per user?
- Is there a limit on stored history (e.g. retention period or maximum number of messages)?
- Is the name and language to be remembered only in the same browser profile (as specified) or also across devices?
- Should the UI show a confirmation or other feedback after a user leaves a group, or should the group entry simply disappear?
- Can the last remaining user leave a group, and what happens to the group if all signed-in users have left it?
