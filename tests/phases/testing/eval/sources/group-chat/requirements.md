---
project: group-chat
version: 1
---

## REQ-1 · Sign up
- type: functional
- priority: must

A user signs up with a name and picks their language.

**Acceptance**
- After sign-up the user is logged in and their language is saved
- A name that is already taken is rejected

## REQ-2 · Create a group
- type: functional
- priority: must

Any user creates a group and becomes a member.

**Acceptance**
- The new group appears in the creator's group list

## REQ-3 · Join a group
- type: functional
- priority: must

A user joins an existing group.

**Acceptance**
- After joining, the group's messages are shown to the user

## REQ-4 · Send a message
- type: functional
- priority: must

A member writes a message in their own language.

**Acceptance**
- The message appears for all members of the group within 2 s

## REQ-5 · Read translated messages
- type: functional
- priority: must

Each reader sees every message in their own language.

**Acceptance**
- A message written in German is shown in English to a member whose language is English
- Messages in the reader's own language are shown unchanged

## REQ-6 · Message history
- type: functional
- priority: must

The history of a group is kept.

**Acceptance**
- A member who opens a group sees the last 100 messages, translated

## REQ-7 · Translation failure
- type: functional
- priority: must

If the translation API fails, the original text is shown.

**Acceptance**
- When the API returns an error or does not answer within 3 s, the original text is shown with the note "not translated"

## NFR-1 · Real time
- type: non-functional
- priority: must

New messages arrive without reloading the page.

**Acceptance**
- A message is visible to other online members within 2 s of sending

## CON-1 · External translation API
- type: constraint
- priority: must

Translation uses an external translation API over HTTPS.

**Acceptance**
- No translation model runs inside the application

## CON-2 · Browser
- type: constraint
- priority: must

The chat runs in a web browser.

**Acceptance**
- All functions work in a current Firefox or Chrome
