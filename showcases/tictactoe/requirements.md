---
project: tictactoe
version: 4
---

## CON-1 · Browser-based tic-tac-toe app
- type: constraint
- priority: must
- source: "A small web app to play tic-tac-toe."

The game is delivered as a web app that runs in a browser and needs no installation.

**Acceptance**
- Opening the app URL in a current browser (Chrome, Firefox, Edge or Safari) shows a 3x3 board and the turn indicator.
- No installation or login is required to start playing.

## REQ-1 · Two players share one computer and pointer
- type: functional
- priority: must
- source: "Two players take turns on the same computer, X starts."

Two people play against each other on the same machine, alternating turns on a single board.

**Acceptance**
- Only one board is shown at a time and both players use the same mouse/pointer on that board.
- No second device, account or network connection is needed to complete a game.

## REQ-2 · X makes the first move of a fresh game
- type: functional
- priority: must
- source: "X starts"

At the start of every fresh game it is X's turn; a restored unfinished game resumes with the stored next player.

**Acceptance**
- When the app opens with no unfinished stored game, or after activating 'New game', the turn indicator shows X before any move is made.
- In a fresh game the first mark placed on the board is an X.
- When an unfinished stored game is restored, the turn indicator shows the stored next player, which may be O.

## REQ-3 · Clicking an empty field places the current player's mark
- type: functional
- priority: must
- source: "I click on an empty field to place my mark"

As a player I want to click an empty cell so that my mark (X or O, according to whose turn it is) appears there.

**Acceptance**
- Clicking an empty cell displays the current player's mark (X or O) in that cell.
- After the mark appears, exactly one cell of the board has changed.

## REQ-4 · Occupied fields cannot be chosen again
- type: functional
- priority: must
- source: "a field that is already taken cannot be chosen again"

A cell that already contains X or O is locked and ignores further clicks.

**Acceptance**
- Clicking a cell that already contains X or O leaves the board unchanged: the same marks remain in the same cells.
- Clicking an occupied cell neither adds a second mark to that cell nor replaces the existing mark.
- Clicking an occupied cell does not pass the turn: the turn indicator stays on the same player.

## REQ-5 · Turn indicator shows whose turn it is while the game is active
- type: functional
- priority: must
- source: "The app shows whose turn it is"

As a player I want to see which mark must move next while the game is active; after a win or draw the result message replaces the turn information so no next player is shown.

**Acceptance**
- In a fresh game the indicator shows X before the first move.
- After each valid move during an active game the indicator switches to the other mark (X→O or O→X).
- After an invalid click on an occupied cell the indicator stays unchanged.
- When a win is declared, the turn indicator area shows no next-player label and the winner message naming X or O is shown instead.
- When a draw is declared, the turn indicator area shows no next-player label and the draw message is shown instead.

## REQ-6 · Detect and announce a win with three in a row
- type: functional
- priority: must
- source: "when someone has three in a row (horizontal, vertical or diagonal) it shows the winner"

As a player I want the app to recognise three identical marks in a horizontal, vertical or diagonal line and show which mark won.

**Acceptance**
- Placing X in the three top-row cells (top-left, top-middle, top-right) shows a winner message naming X.
- Each of the three rows, three columns and two diagonals is recognised as a winning line when all three cells hold the same mark.
- The winning message names the winning mark (X or O) and appears as soon as the third mark of the line is placed.

## REQ-7 · Declare a draw when the board is full without a winner
- type: functional
- priority: must
- source: "When all nine fields are full and nobody has won, it shows a draw."

As a player I want the app to tell me the game is a draw when no cell is left and no line was completed.

**Acceptance**
- After the ninth mark is placed on a board with no winning line, the app shows a draw message.
- No winner message is shown in that situation.

## REQ-8 · No moves are possible after the game ends
- type: functional
- priority: must
- source: "After a game ends, no more moves are possible"

Once a win or a draw has been declared, the board is locked.

**Acceptance**
- Clicking any empty cell after a win or draw message appears adds no mark to the board.
- After a win or draw, the turn indicator shows no next player and does not change.

## REQ-9 · Start a new game after the previous one ended
- type: functional
- priority: must
- source: "I can start a new game"

As a player I want a 'New game' control once a game has ended so that I can play again. Whether the same control is also offered or offered at any time during an active game is not specified by the developer and is listed as an open question.

**Acceptance**
- A 'New game' control is present and usable when a win or draw message is shown.
- Activating it clears all nine cells and sets the turn indicator back to X.
- The new game starts with the existing score values unchanged.

## REQ-10 · Score keeps totals for X wins, O wins and draws
- type: functional
- priority: must
- source: "The app also keeps a score of how many games X won, O won and ended in a draw."

As a player I want a running scoreboard of wins for X, wins for O and draws so that I can see the overall result across games. This requirement is kept word-for-word as before the change request; its first acceptance item still refers to localStorage and therefore needs the developer's explicit approval to be reworded for server-side storage (see open questions).

**Acceptance**
- The app displays three counters labelled X wins, O wins and draws; when localStorage for the app origin is empty, all three counters show 0.
- When X wins, only the X-wins counter increases by 1.
- When O wins, only the O-wins counter increases by 1.
- When a game ends in a draw, only the draws counter increases by 1.
- The matching counter increases exactly once per game, at the moment the result is first declared.
- Starting a new game does not change any counter.

## REQ-11 · Persist score and an unfinished game across app container restarts
- type: functional
- priority: must
- source: "The score and a game in progress should still be there after the app restarts."

As a player I want the scoreboard and an unfinished game to be restored when I reload the app, reopen it in the same browser, or after the app container has been restarted, so that nothing is lost. Data is kept server-side in SQLite on a Docker volume and scoped to one browser by a browser-scoped identifier: an opaque random ID that the app generates on the first visit, sets as a first-party cookie for the app origin and that the browser sends with every request; it survives reloads, tab closure and browser restarts until that cookie is deleted.

**Acceptance**
- After at least one completed game, restarting the app container and reloading the page in the same browser shows the same X-wins, O-wins and draw counters as before the restart.
- With a game unfinished, restarting the app container and reloading the page in the same browser shows the same marks in the same cells and the turn indicator for the player whose turn was next.
- With a game unfinished, closing the tab and reopening the app URL in the same browser shows the same board and next-player indicator.
- With a game unfinished, closing the browser and reopening the app in the same browser (identifier cookie still present) shows the same board and next-player indicator.
- The score counters and the unfinished game are stored server-side in a SQLite database file that resides on a Docker volume, so that the data survives stopping, removing and recreating the app container as long as that volume is kept.
- State is scoped to a single browser identified by the browser-scoped identifier cookie: opening the app in a different browser or a different browser profile (a different identifier cookie) shows 0 for all three counters and an empty board, not the first browser's data.
- Deleting the identifier cookie for the app origin and reloading the page yields a new identifier, so the app shows X wins = 0, O wins = 0, draws = 0 and an empty board, while other browsers' stored data is unchanged.
- If multiple tabs of the same browser are open, the app does not synchronise live between them; after a reload a tab shows the state most recently saved by any tab.
- State previously kept in browser localStorage is discarded, not migrated: any pre-existing localStorage entries for the app are ignored and are never imported into the stored score or board.

## CON-4 · Server-side SQLite file on a Docker volume is the only persistence path for score and board
- type: constraint
- priority: must
- source: "stored server-side in SQLite in a file held on a Docker volume"

The score counters and the board of an unfinished game are persisted only in a server-side SQLite database file stored on a Docker volume; the app creates the file and its schema automatically when it starts with an empty volume. Data is scoped per browser via a browser-scoped identifier (an opaque random ID set as a first-party cookie for the app origin on first visit, carrying no game or score data), with no account, login or backend identity beyond that identifier. The identifier cookie is the only client-side stored value; no score or board data is kept client-side.

**Acceptance**
- After a valid move in an active game, the SQLite database file on the Docker volume contains the board, next-player and score data for the requesting browser's identifier, and a reload of that browser restores exactly that state.
- Starting the app with a new or empty Docker volume creates the SQLite file and its tables automatically, after which the app shows X wins = 0, O wins = 0, draws = 0 and an empty board with X to move.
- Stopping, removing and recreating the app container while keeping the Docker volume preserves the SQLite file, and the score and unfinished game are still restored afterwards.
- Deleting the SQLite file from the Docker volume (or removing the volume) and restarting the app yields X wins = 0, O wins = 0, draws = 0 and an empty board.
- When a game ends in a win or a draw, the stored in-progress board data for that browser is cleared (or marked finished and ignored on load), so that only the updated score counters persist; the stored board is not restored as a playable or finished game.
- The only client-side value the app stores is the browser-scoped identifier cookie; no localStorage, sessionStorage, IndexedDB or other client-side store holds score counters or board data, and the identifier cookie contains no game or score data.
- No account, login or identity beyond the browser-scoped identifier is required to save or restore score and game state.
- Two different browsers or browser profiles have different identifier cookies and see separate score counters and separate unfinished games; deleting the identifier cookie yields a new identifier with 0 counters and an empty board.

## REQ-12 · Finished games are not restored; the app reopens with an empty board
- type: functional
- priority: should
- source: "start with an empty board"

Inferred from the answer 'start with an empty board': when the stored game has already ended in a win or a draw, the app opens with an empty board and X to move and no result message, while the score counters are kept. This is a proposal, not a statement of the developer; confirmation is listed in the open questions.

**Acceptance**
- After a game ends in an X win, reloading the page shows nine empty cells, a turn indicator showing X, no winner message, and the X-wins counter including that win.
- After a game ends in an O win, reloading the page shows nine empty cells, a turn indicator showing X, no winner message, and the O-wins counter including that win.
- After a game ends in a draw, reloading the page shows nine empty cells, a turn indicator showing X, no draw message, and the draws counter including that draw.
- After a finished game is discarded on restart, the board is immediately playable with X to move.

## REQ-13 · Score counters return to 0 only when the stored server-side data is deleted
- type: functional
- priority: must
- source: "browser storage for the app is cleared"

Reinterpreted for server-side persistence: the score counters of a browser return to 0 only when the data stored for that browser is deleted (SQLite file or Docker volume removed, or the browser's identifier cookie deleted), or when that browser has no stored score yet. This rewording is required because the original localStorage-based wording contradicts REQ-11 and the new constraint; the developer's confirmation is listed in the open questions.

**Acceptance**
- Starting the app with an empty Docker volume, or after deleting the SQLite file from the volume, and reloading the page shows X wins = 0, O wins = 0 and draws = 0.
- Deleting the app's identifier cookie and reloading the page shows X wins = 0, O wins = 0 and draws = 0 for the resulting new identifier.
- Completing or starting games in an unchanged browser without deleting stored data never sets any counter of that browser back to 0.
- Deleting one browser's identifier cookie or stored rows does not change another browser's counters.

## CON-3 · App service is reachable on port 8001
- type: constraint
- priority: must
- source: "service port 8001 instead of 8000"

The app's web service is served on TCP port 8001 rather than 8000. Whether 8001 is a fixed value or only the default (overridable by configuration) and which interface the service binds to are not specified by the developer and are listed as open questions.

**Acceptance**
- Starting the app's service makes the game load at http://localhost:8001/ and the 3x3 board and turn indicator are served from that URL.
- No request to the app on port 8000 is intended to be served: after startup the app is not reachable at http://localhost:8000/ (the check concerns the app, not whether the port is free of unrelated processes).
- Any start command, configuration file or link that refers to the app's port uses 8001.

## Open questions
- REQ-10 was kept word-for-word as instructed, so its first acceptance item still says counters show 0 'when localStorage for the app origin is empty', which contradicts the server-side SQLite persistence in REQ-11/CON-4. Does the developer approve rewording it to 'when no score has been stored yet for this browser identifier'?
- REQ-13 was kept in scope but had to be reworded, because its original localStorage-based reset behaviour contradicts server-side persistence. Does the developer approve the new definition (counters return to 0 only when the SQLite data or the browser identifier cookie is deleted)?
- The browser-scoped identifier is proposed as an opaque random ID set by the app as a first-party cookie for the app origin. Is a cookie acceptable, or should the identifier be created and stored some other way (e.g. a server-generated value returned on first page load and kept in the page's own store)?
- Should deleting the identifier cookie / clearing site data for the app reset that browser's score to 0 (as currently specified), or should the user be able to regain the previous score?
- On restart after a finished game (win or draw), should the app really open with an empty board and X to move (as proposed in REQ-12), or should it restore the finished game with its result message and board visible?
- Is 'New game' available only after a win or draw, or at any time so a player can abandon a game in progress? If it is available during play, does abandoning a game leave the score untouched?
- Should the app offer an in-app control to reset the score to 0, or can scores only be reset by deleting the stored SQLite data / identifier cookie?
- Is port 8001 a fixed requirement, or only the default that may be changed by configuration/environment variable?
- Must the service bind only to localhost or to all network interfaces?
- Is the SQLite file path, volume name and database filename fixed, and should the app fail fast or recreate the schema if the file exists but is corrupt or has an unexpected schema?
