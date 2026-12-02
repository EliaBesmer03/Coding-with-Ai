# End-to-end run: Group chat (live models)

- Date: 2026-12-02 17:33
- Outcome: **complete: P1-P7 approved and the change closed**, total 2.7 min, 12 actions, 3 red cards (stops)
- Description: A real-time group chat in the browser where several users write in their own language and every message is automatically translated into each reader's language using an external translation API.
- Maintenance change: A member can leave a group; after leaving, the group's new messages are no longer shown to them and the group disappears from their group list.
- Workspace: `workspaces-e2e/group-chat-1202-1241`

## Time per phase

| Phase | Minutes |
|---|---|
| tests | 2.6 |
| deployment | 0.1 |
| maintenance | 2.7 |

## Stops (red cards)

- 0.2 min, tests: Something went wrong in this step. → Accept proposal (200)
- 1.1 min, tests: 8 tests fail → Describe correction (202)
- 2.5 min, tests: 8 tests fail → Describe correction (202)

## Every action

| min | page | card | action | took (s) |
|---|---|---|---|---|
| 0.2 | tests | error: Something went wrong in this step. | Accept proposal (200) | 12 |
| 1.1 | tests | error: 8 tests fail | Describe correction (202) | 52 |
| 1.2 | tests | review: A proposal is waiting for your decision | Accept proposal (200) | 9 |
| 2.5 | tests | error: 8 tests fail | Describe correction (202) | 78 |
| 2.6 | tests | review: A proposal is waiting for your decision | Accept proposal (200) | 4 |
| 2.6 | tests | review: Check the tests and approve | Approve (200) | 0 |
| 2.6 | maintenance | review: CHG-1 waits for the tests | drive tests | 155 |
| 2.6 | maintenance | idle: Next step of CHG-1: update deployment | Run the next step (202) | 0 |
| 2.7 | deployment | review: A proposal is waiting for your decision | Accept proposal (200) | 7 |
| 2.7 | deployment | review: Check the deployment and approve | Approve (200) | 0 |
| 2.7 | maintenance | review: CHG-1 waits for the deployment | drive deployment | 7 |
| 2.7 | maintenance | done: Every step of CHG-1 is approved | Close the change (202) | 0 |
