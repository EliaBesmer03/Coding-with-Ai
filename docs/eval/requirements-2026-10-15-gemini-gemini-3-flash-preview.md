# P1 eval: requirements agent (2026-10-15)

Models used (answers per model): gemini/gemini-3-flash-preview x17, gemini/gemini-3.6-flash x2, gemini/gemini-3.8-flash x2

| Case | Expected questions | Rounds | Requirements | Open questions | Findings after review | Invented sources | LLM calls | Seconds |
|---|---|---|---|---|---|---|---|---|
| vague-todo | yes ✗ | 0 | 0 | 0 | none | 0 | 1 | 246 |
| clear-todo-cli | no | 0 | 8 | 4 | none | 0 | 4 | 64 |
| library-web | either | 2 | 11 | 8 | none | 0 | 6 | 87 |
| vague-booking | yes | 2 | 9 | 8 | none | 0 | 6 | 112 |
| group-chat-translation | either | 1 | 9 | 5 | none | 0 | 5 | 387 |
| todo-de | no | 0 | 0 | 0 | none | 0 | 1 | 132 |

## Questions the analyst asked

- **vague-todo** (too vague: users and platform unknown): none
  - error: `ModelUnavailableError('no model available for role \'reasoning\': gemini/gemini-3.6-flash (ServiceUnavailableError: litellm.ServiceUnavailableError: GeminiException - {\n  "error": {\n    "code": 503,\n    "message": "This model is currently experiencing high demand. Spikes in demand are usually tem`
- **clear-todo-cli** (small showcase; everything essential is given): none
- **library-web** (medium showcase; login details may or may not be asked): Who performs the action of borrowing a book in the system?; How do members authenticate to view their loans online?; How is the borrowing process initiated in the system?; How are books marked as returned?; Can the library have multiple physical copies of the same ISBN?
- **vague-booking** (too vague: who books what, where, how): What is the primary use case for these rooms?; On what platform should the system be available?; Who are the users and how do they access the system?; Does the system need to process payments?; How should users be authenticated to use the app?; Are the 30-minute slots fixed blocks or can meetings start at any time?; Can an employee book multiple consecutive slots for a single long meeting?
- **group-chat-translation** (larger showcase: real-time, external API, several users): How should users be identified and authenticated?; Does the application support multiple separate chat rooms or a single global chat?; How should the system determine the 'reader's language' for translation?
- **todo-de** (German description; requirements should be German): none
  - error: `ModelUnavailableError('no model available for role \'reasoning\': gemini/gemini-3.6-flash (RateLimitError: litellm.RateLimitError: litellm.RateLimitError: geminiException - {\n  "error": {\n    "code": 429,\n    "message": "You exceeded your current quota, please check your plan and billing details.`
