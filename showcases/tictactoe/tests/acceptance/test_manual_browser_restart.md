# Test acceptance · tictactoe

## TST-1 · Board starts empty, not full and without a winning mark

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Inspect all nine cells with get_cell and is_empty, then call is_full and winning_mark.
- Expected: All nine cells are empty, is_full is false, and winning_mark is None.

## TST-10 · O completing a line sets the O win result

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Place O at (2,1), the cell that completes the column.
- Expected: The game is over and result is O_WINS.

## TST-11 · Occupied cell click does not change the board or the turn

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Attempt to place a mark at the occupied cell (0,0).
- Expected: The attempt returns false, X remains the only mark at (0,0), no mark appears elsewhere, and current_player stays O.

## TST-12 · A valid first move places X and switches the turn to O

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Place the first mark at (0,0).
- Expected: The placement returns true, get_cell(0,0) is X, and current_player becomes O.

## TST-13 · Reset returns the game to a playable X turn

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Call reset, inspect the board and turn, then place a first mark at (0,0).
- Expected: After reset every cell is empty, result is None, is_over is false and current_player is X; the next placement succeeds and puts X at (0,0).

## TST-14 · Top-row X line declares an X win as soon as the third mark is placed

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Place X at (0,2), the third top-row cell.
- Expected: The placement returns true, the game is immediately over, and result is X_WINS.

## TST-15 · ScoreBoard from_dict defaults missing counters to zero

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_scoreboard.py`
- Action: Call ScoreBoard.from_dict with the empty dictionary.
- Expected: The resulting scoreboard reports X wins = 0, O wins = 0 and draws = 0.

## TST-16 · New scoreboard starts with all counters at zero

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_scoreboard.py`
- Action: Inspect x_wins, o_wins and draws.
- Expected: All three counters are 0 before any result is recorded.

## TST-17 · Recording a result increments only the matching counter

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_scoreboard.py`
- Action: Record X_WINS on the first, O_WINS on the second and DRAW on the third, then inspect all counters of each.
- Expected: X_WINS leaves X wins = 1 and the other counters 0; O_WINS leaves O wins = 1 and the others 0; DRAW leaves draws = 1 and the others 0.

## TST-18 · ScoreBoard serialization round-trips its counters

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_scoreboard.py`
- Action: Call to_dict and pass the resulting mapping to from_dict.
- Expected: The reconstructed ScoreBoard reports X wins = 2, O wins = 3 and draws = 4.

## TST-19 · A draw result maps to a draw message

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call result_message with GameResult.DRAW.
- Expected: The returned message announces a draw and names no winner.

## TST-2 · Board is full after nine non-winning marks

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Call is_full and winning_mark.
- Expected: is_full is true and winning_mark is None because no line is complete.

## TST-20 · New game clears the board, resets X and keeps the score

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call new_game and inspect the board, current player and score counters.
- Expected: All nine cells are empty, current_player is X, and X wins = 1, O wins = 2 and draws = 3 are unchanged.

## TST-21 · Identifier is generated when no cookie is present

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Read the resolved identifier of both controllers.
- Expected: Each controller resolves a non-empty opaque identifier and the two generated identifiers differ.

## TST-22 · An existing cookie value is reused as the identifier

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Read the resolved identifier.
- Expected: The resolved identifier equals the supplied cookie value 'browser-a', so the same browser keeps reading its own stored rows.

## TST-23 · Result is recorded in the score exactly once

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Play the winning move, then click several further empty cells.
- Expected: Only the counter matching the declared result is 1 and the other two are 0 even after the further clicks, which are rejected.

## TST-24 · Click after game over leaves the board and the turn unchanged

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call select_cell on an empty cell and inspect the board and current_player.
- Expected: select_cell returns false, no mark is added to the empty cell, and current_player stays unchanged.

## TST-25 · select_cell places the current mark and switches the turn

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call select_cell(0, 0) and then select_cell(1, 1).
- Expected: The first call places X at (0,0) and makes current_player O; the second places O at (1,1) and makes current_player X.

## TST-26 · select_cell on an occupied cell changes nothing

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call select_cell(0, 0) again.
- Expected: The call returns false, get_cell(0,0) remains X, and current_player stays O.

## TST-27 · start loads the stored score for the identifier

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Create a GameController with cookie value 'browser-a' and call start.
- Expected: The controller's score shows X wins = 5, O wins = 6 and draws = 7.

## TST-28 · start restores an unfinished game whose next player is O

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Create a GameController with cookie value 'browser-a' and call start.
- Expected: The board shows the stored X at (0,0), the other cells are empty, and current_player is O rather than X.

## TST-29 · start without a stored game shows an empty board with X and is playable

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Create a GameController, call start, then select the first cell.
- Expected: start leaves nine empty cells with current_player X and no result, and the first select_cell places X, so the board is immediately playable.

## TST-3 · Board accepts an empty cell and rejects an occupied cell

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Attempt to place O at row 0, column 0, then place O at row 0, column 1.
- Expected: The occupied-cell placement returns false and leaves X as the only mark at (0,0); the empty-cell placement returns true and get_cell(0,1) is O.

## TST-30 · Winner message names the winning mark

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/service/test_controller.py`
- Action: Call result_message with GameResult.X_WINS and with GameResult.O_WINS.
- Expected: The X_WINS message names X as the winner, the O_WINS message names O as the winner, and the two messages differ.

## TST-31 · Deleted identifier cookie yields zero counters and an empty board without touching other browsers

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke index(request) and inspect the rendered page together with the stored rows of 'browser-b'.
- Expected: The page shows X wins = 0, O wins = 0, draws = 0 and nine empty cells with X to move, and 'browser-b' still has its stored score and unfinished game.

## TST-32 · A draw over the routes shows the draw message and no next player

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Submit the nine moves that fill the board without a winning line through select(request, row, col) and inspect the final page.
- Expected: The final page shows a draw message, no next-player label, and no winner message.

## TST-33 · Reload after a draw shows an empty board, X to move and the draw counted

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Request GET / again with cookie 'browser-a' and inspect the returned page.
- Expected: The page shows nine empty cells, a turn indicator for X, no draw message, and draws = 1 with X wins = 0 and O wins = 0.

## TST-34 · Reload after a finished game shows an empty board, X to move and the kept score

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Request GET / again with cookie 'browser-a' and inspect the page, then place a first mark on the returned board.
- Expected: The page shows nine empty cells, a turn indicator for X, no winner message and X wins = 1, and the first placement succeeds.

## TST-35 · Reload after an O win shows an empty board, X to move and the O win counted

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Request GET / again with cookie 'browser-a' and inspect the returned page.
- Expected: The page shows nine empty cells, a turn indicator for X, no winner message, and O wins = 1 with X wins = 0 and draws = 0.

## TST-36 · Board page renders nine cells, the turn indicator and the three counters

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke index(request) with cookie value 'browser-a' and inspect the returned HTML.
- Expected: The HTML contains one 3x3 board of nine empty cells, a turn indicator showing X, and counters labelled for X wins, O wins and draws each reading 0.

## TST-37 · First visit response sets an identifier cookie and no other client-side value

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke index(request) and read the Set-Cookie header and the HTML of the response.
- Expected: The response sets exactly one first-party cookie whose value is a non-empty opaque identifier, and the cookie value contains none of the board cells or score counters.

## TST-38 · New game route clears the board, resets X and keeps the score

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke new_game(request) with cookie 'browser-a' and inspect the page.
- Expected: The returned page shows nine empty cells, a turn indicator showing X, no result message, the New game control, and X wins = 1 with O wins = 0 and draws = 0.

## TST-39 · Rendered page carries no client-side storage of score or board

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke index(request) with cookie 'browser-a' and scan the returned HTML for client-side storage usage and for the counter values.
- Expected: The HTML contains no localStorage, sessionStorage or IndexedDB usage, and the counters 1, 2 and 3 are rendered by the server from the stored score.

## TST-4 · Board reset clears all nine cells

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Call reset, then inspect all nine cells with get_cell and is_empty.
- Expected: After reset all nine cells are empty and is_empty is true for every coordinate.

## TST-40 · select route places the current mark in the clicked cell

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke select(request, 0, 0) with cookie value 'browser-a' and inspect the returned HTML.
- Expected: The page shows X in the top-left cell, the other eight cells empty, and a turn indicator showing O.

## TST-41 · select route ignores a click on an occupied cell

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke select(request, 0, 0) again with the same cookie and inspect the returned HTML.
- Expected: The top-left cell still shows X only, no O is added there and no mark appears elsewhere, and the turn indicator still shows O.

## TST-42 · Two identifier cookies see separate score and separate unfinished games

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Invoke index(request) with cookie 'browser-a' and then with cookie 'browser-b'.
- Expected: The 'browser-a' page shows X wins = 1 and the unfinished X at (0,0) with O to move, while the 'browser-b' page shows all counters 0 and nine empty cells with X to move.

## TST-43 · A win over the routes shows the winner message, no next player and the New game control

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_app_routes.py`
- Action: Submit the winning top-row X sequence through select(request, row, col) with cookie 'browser-a' and inspect the final page.
- Expected: The final page shows a winner message naming X, shows no next-player label, and offers the New game control.

## TST-44 · Starting a new game in an unchanged browser keeps existing non-zero counters

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_controller.py`
- Action: Create a GameController with cookie 'browser-a', call start, call new_game, then create a second GameController with the same cookie and call start; inspect the second controller's score.
- Expected: The score remains X wins = 2, O wins = 1 and draws = 1; starting a new game in the unchanged browser does not reset any counter to 0.

## TST-45 · Deleting the SQLite file yields zero counters for that browser

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Open a new store on the same path so the schema is recreated, and load the score for 'browser-a'.
- Expected: The recreated store is usable and the score for 'browser-a' reads X wins = 0, O wins = 0 and draws = 0.

## TST-46 · Unknown identifier loads an all-zero score

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Call load_score for identifier 'browser-new'.
- Expected: The returned scoreboard reports X wins = 0, O wins = 0 and draws = 0.

## TST-47 · No stored unfinished game loads as None

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Call load_unfinished_game for identifier 'browser-a'.
- Expected: The call returns None, so the app falls back to an empty board with X to move.

## TST-48 · Saved unfinished game round-trips marks and next player

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Save the game for 'browser-a' and load it back with a fresh repository over the same file.
- Expected: The loaded game has X at (1,1), O at (2,0), all other cells empty and current_player X.

## TST-49 · Saved score is stored per identifier and reloaded exactly

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Save the score for 'browser-a', then load it back with a new repository over the same file.
- Expected: The reloaded scoreboard reports X wins = 3, O wins = 1 and draws = 2.

## TST-5 · Board detects every row, column and diagonal winning line

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Call winning_mark on each of the eight boards.
- Expected: Every one of the eight boards returns the mark placed in that line from winning_mark.

## TST-50 · Saving a finished game removes the unfinished-game row

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Play the game to a win, save it again, then call load_unfinished_game for 'browser-a'.
- Expected: After the finished game is saved, load_unfinished_game returns None for that identifier while the stored score row remains readable.

## TST-51 · Stored data of one identifier is isolated from another

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_repository.py`
- Action: Load score and unfinished game for 'browser-b', then reload both for 'browser-a'.
- Expected: For 'browser-b' the score reads 0/0/0 and the unfinished game is None, while 'browser-a' still reads X wins = 4 with its unfinished game.

## TST-52 · A new empty SQLite file gets its schema created automatically

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_sqlite_store.py`
- Action: Construct the store so the schema is ensured, read an unknown key, write it, then read it again.
- Expected: The database file is created, reading the unknown key returns None, and after set_item the same key returns the written value.

## TST-53 · Stored items are scoped by browser identifier

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_sqlite_store.py`
- Action: Write key 'score' with value 'a' for 'browser-a' and value 'b' for 'browser-b', then read both and a third unknown identifier.
- Expected: get_item('score', 'browser-a') returns 'a', get_item('score', 'browser-b') returns 'b', and the third identifier returns None.

## TST-54 · Removing an item affects only that identifier's row

- Level: `integration`
- Mode: `automated`
- Target: `tests/integration/test_sqlite_store.py`
- Action: Remove key 'game' for 'browser-a' and read the key for both identifiers.
- Expected: get_item('game', 'browser-a') returns None while get_item('game', 'browser-b') still returns the stored value.

## TST-55 · A full game over HTTP declares X as winner and counts the win exactly once

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_play_game_over_http.py`
- Action: Fetch GET /, submit the winning X sequence with POST /select, then submit one more POST /select for an empty cell and fetch GET / again.
- Expected: After the winning move the page shows a winner message naming X and no next-player label; the extra click adds no mark; the final page shows X wins = 1, O wins = 0 and draws = 0.

## TST-56 · The game loads with no installation or login from the app URL

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_play_game_over_http.py`
- Action: Request GET / with no credentials or login step and inspect the status and body.
- Expected: The request succeeds without any login or installation step and the body already contains the 3x3 board and the turn indicator.

## TST-57 · Two browser cookies over HTTP keep separate score and board

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_play_game_over_http.py`
- Action: Win a game with the first jar, then fetch GET / with the second jar and compare both pages.
- Expected: The first profile shows X wins = 1 while the second profile shows X wins = 0, O wins = 0, draws = 0 and an empty board with X to move.

## TST-58 · Board page is served on TCP port 8001 and not on 8000

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_port_8001.py`
- Action: Request http://127.0.0.1:8001/ and then attempt a connection to http://127.0.0.1:8000/ with a standard-library HTTP client.
- Expected: Port 8001 answers with a success status carrying the board and turn indicator, while the app is not reachable on port 8000.

## TST-59 · Runtime entrypoint and page links use port 8001

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_port_8001.py`
- Action: Fetch http://127.0.0.1:8001/ and inspect the response body's board form actions and navigation links.
- Expected: The service answers on port 8001 and every form action or navigation link on the page resolves against that 8001 origin (or a relative URL served by it), so no app URL points at port 8000.

## TST-6 · Board reports no winning mark without a complete line

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_board.py`
- Action: Call winning_mark.
- Expected: winning_mark is None.

## TST-60 · Score survives a restart of the app service

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_restart_persistence.py`
- Action: Stop the service process, start it again over the same data directory, and fetch GET / with the same cookie jar.
- Expected: The reloaded page shows the same score counters as before the restart, namely X wins = 1, O wins = 0 and draws = 0.

## TST-61 · Unfinished game with next player O survives a restart of the app service

- Level: `system`
- Mode: `automated`
- Target: `tests/system/test_restart_persistence.py`
- Action: Stop the service process, start it again over the same data directory, and fetch GET / with the same cookie jar.
- Expected: The reloaded page shows X in the top-left cell, eight empty cells, and a turn indicator showing O.

## TST-62 · Closing the tab and the browser restores the unfinished game and score

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_browser_restart.md`
- Arrange: Open the app in a browser, start a game from the app URL, and leave it unfinished with at least one X and one O on the board and a known next player; record the marks and their cells, the turn indicator for that next player, and the score counters before closing anything.
- Action: Close the tab, reopen the app URL, then close the whole browser and reopen the app URL again.
- Expected: Both reopenings show the recorded marks in the same cells and the recorded turn indicator for the player whose turn was next, with the recorded score counters unchanged, as long as the identifier cookie is still present.
- Manual reason: Tab and browser process lifecycle with a persistent first-party cookie is a real-browser interaction with no approved browser-automation dependency; the equivalent server-side restore path is covered by automated controller and repository tests.

## TST-63 · Cross-browser visual check of the board and turn indicator

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_cross_browser.md`
- Action: Visually inspect the rendered page in each of the four current browsers.
- Expected: Each browser shows the 3x3 board and the turn indicator with no layout breakage.
- Manual reason: The approved dependencies contain no browser-automation package, so real cross-browser rendering cannot be checked automatically; the HTTP contract of the same page is covered by the automated route tests.

## TST-64 · Score and unfinished game survive stopping, removing and recreating the container

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_docker_volume.md`
- Action: Stop the container, remove the container, recreate it from the same image with the same volume, and reload the app in the same browser.
- Expected: The reloaded page shows the same score counters and the same unfinished marks with the same next player as before the container was removed.
- Manual reason: Docker container lifecycle and volume handling is an infrastructure operation outside the approved Python test dependencies; the server-side SQLite contract it exercises is covered by the automated repository and restart tests.

## TST-65 · Two open tabs do not synchronise live but reload shows the latest saved state

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_multiple_tabs.md`
- Action: Play a move in the first tab, observe the second tab, then reload the second tab.
- Expected: The second tab does not update on its own, and after reload it shows the state most recently saved by the first tab.
- Manual reason: Cross-tab live-update behaviour requires two real browser tabs and is not expressible with the approved dependencies; the saved-state contract is covered by the automated route and repository tests.

## TST-66 · Two people play one game on the same board with the same pointer

- Level: `acceptance`
- Mode: `manual`
- Target: `tests/acceptance/test_manual_two_player_play.md`
- Action: Two people take turns clicking cells on the single visible board with the same mouse, using no second device or account.
- Expected: Only one board is shown, both players act on it with the same pointer, and a complete game can be finished without a second device, account or network connection.
- Manual reason: Verifying that a single shared pointer and a single board suffice for two people is an interactive human-acceptance judgement that no approved automation dependency can perform.

## TST-7 · Full board without a line is declared a draw

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Place the ninth mark in the remaining empty cell.
- Expected: The placement returns true, the game is over, result is DRAW, and no winner result is produced.

## TST-8 · Fresh game starts with X and is not over

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Inspect current_player, result, is_over and every cell of the board.
- Expected: current_player is X, result is None, is_over is false, and every board cell is empty.

## TST-9 · No move is possible after a win

- Level: `unit`
- Mode: `automated`
- Target: `tests/unit/domain/test_game.py`
- Action: Attempt to place a mark in the recorded empty cell.
- Expected: The attempt returns false, no mark is added, the board is unchanged, current_player is unchanged and result remains X_WINS.
