# Walkthrough „Habit Tracker“ (P1–P7): Feedback

**Projekt:** Web-App für Gewohnheiten mit täglichem Abhaken, aktuellem und längstem Streak. Die Daten bleiben über Neustarts erhalten (SQLite auf einem Docker-Volume).
**Wartungsauftrag (P7):** ein automatischer **wöchentlicher Joker**. Pro Kalenderwoche (ab Montag) bricht der erste verpasste Tag den Streak nicht ab, ein zweiter schon.
**Zeitraum:** 25.–28.11.2026 · Modell: `openrouter/deepseek/deepseek-v4.1-flash-1017`
**Ergebnis:** Alle Phasen sind approved, CHG-1 ist abgeschlossen (`done`). 44/44 Tests sind grün, und die App läuft mit Docker Compose.
**aise-Fixes:** 28 Commits auf Branch `walkthrough-habits`, jeweils mit fehlschlagendem Test vorab. Am Ende liefen alle Checks durch (pytest 1506 passed, ruff, mypy). Der Branch ist jetzt in `main`.

Erstmals mit der **neuen Oberfläche** durchgespielt (Übersicht, Pipeline-Leiste, eine „Next step“-Karte pro Phase, Gespräch pro Phase). Vorgehen wie bei Expenses: Bei jedem Fehlschlag habe ich `.aise/workflow.json`, die Gespräche und `design/design.json` gelesen und die Ursache als Artefakt-, Design- oder aise-Fehler eingeordnet.

---

## Ergebnisse pro Phase

### P1 Requirements
**Funktioniert.** Es entstanden 13 Anforderungen, ohne Abbruch. Die Probleme lagen alle in der neuen Oberfläche:

- 🐞 Unten rechts erschien während eines Laufs „another operation is still running“. → `8773baf`
- 🐞 Nach dem Ende eines Laufs aktualisierte sich die Seite nicht, und die Uhr im Chat lief weiter. → `07e0bbd`, `02b8d2d`
- 🐞 Von mehreren angestoßenen Aktualisierungen kam nur die letzte an (htmx-Warteschlange ohne `source`). → `9f8f638`

### P2/P3 Design
**Erst nach Korrektur.** Der erste Entwurf hatte einen Komponenten-Zyklus und rief eine Operation auf, die es nicht gab. Die Reparatur in aise hatte nur eine Runde, und das Approve war trotz Fehlern möglich.

- 🐞 Jetzt gibt es eine zweite, gezielte Reparaturrunde. Approve ist gesperrt, solange Prüffehler offen sind, und „Let aise fix them“ behebt sie mit einem Klick. → `1827d63`
- Prompt-Ergänzungen: keine Zyklen, eine Domain-Komponente für gemeinsame Entitäten, und eine ID, die erst beim Speichern entsteht, kommt aus `add()` zurück. → `4bcafb2`

### P4 Code: Läuft es beim ersten Versuch durch?
**Nein.** Es gab mehrere Abbrüche, einer davon nach etwa 9 Minuten. Fast alle kamen von **zu strengen Prüfungen in aise**:

- 🐞 Eine Ressource durfte keine Klasse bedienen, die eine Python-Datei implementiert. → `bf834e0`
- 🐞 Requirement-IDs als Beleg für eine Abhängigkeit wurden abgelehnt. → `4008911`
- 🐞 Fehlende Interaktions-Trace-IDs führten zum Abbruch. Jetzt ergänzt aise sie deterministisch. → `b0185a7`
- 🐞 `except X: pass` galt als Platzhalter. → `13c3568`
- 🐞 Ein Konstruktor-Schritt im Sequenzdiagramm war nicht durch `Klasse(...)` erfüllt. → `5bb14ae`
- 🐞 Alles oder nichts: Bei einem Restfehler war der ganze Code verloren. Jetzt bleibt er erhalten, und die Fehler werden gezielt behoben. → `c1afd36`

### P5 Tests: Findet der Systemtest echte Defekte?
**Ja, drei echte Produktfehler**, die P4 durchgelassen hatte:
- `Habit.id` war read-only, wurde aber zugewiesen.
- Die Argumente von `HabitService` waren vertauscht.
- Es gab keine FastAPI-App mit Routen (`controller.app`).

Ein Lauf dauerte bis zu **25 Minuten**. Behobene aise-Fehler:
- 🐞 Konstante Testwerte wie `ZoneInfo(...)` und `re.compile(..., re.IGNORECASE)` galten als Modul-Seiteneffekt. → `878aafc`, `b51bfc7`
- 🐞 Im Test-Image fehlte `httpx`, das der FastAPI-TestClient braucht. → `70b4bc5`
- 🐞 Die Pseudo-Frage „Review the persisted run evidence“ wurde wie eine echte Frage mit „Answer“ angezeigt. Dadurch ging eine Code-Korrektur an die Tests statt an den Code. → `70b4bc5`
- 🐞 Die betroffenen Tests einer Revision hat das Modell selbst aufgelistet, und das ging dreimal schief. Jetzt rechnet aise sie aus. → `8380afd`
- 🐞 Ein roter Pre-check musste von Hand neu beschrieben werden. Jetzt gibt es eine automatische Korrektur. → `da47deb`
- 🐞 Eine durch einen Serverstopp unterbrochene Phase blieb auf „working“ stehen. → `544f356`

### Ursachenanalyse: Warum so viele Fehler?
Nach der Häufung habe ich tiefer gegraben und fünf strukturelle Ursachen gefunden:

1. In P4 gab es **keine Typ- oder Ausführungsprüfung**. Die drei Produktfehler fielen deshalb erst in P5 auf, jeweils nach einem langen Lauf. mypy findet alle drei in unter einer Sekunde.
2. **Meinungen des LLM-Reviewers steuerten Änderungen.** Eine falsche Meldung „identifier-not-propagated“ liess den Editor `repository.py` umschreiben und brachte den `habit.id`-Fehler zurück.
3. **Überangepasste Prüfungen** stoppten ganze Phasen (siehe P4).
4. **Widersprüche im Design** (Zyklus, fehlende Operation) kamen bis in den Code.
5. **Zu grosser Kontext** für ein schnelles Modell mit wenig Reasoning.

Daraus entstanden die Massnahmen A–E:
- **A:** mypy in P4. Was zur Laufzeit abstürzt, blockiert, der Rest ist eine Warnung. → `61313aa`
- **B:** Reviewer-Befunde sind nur noch Hinweise, und eine Reparatur bleibt auf die geänderten Dateien beschränkt. → `c420afc`
- **C:** Modellparameter pro Rolle: Die Schreiber von Code und Tests denken mit `reasoning_effort = medium`. → `430f26d`
- **D:** Doppelten Kontext aus den Revisionsaufträgen entfernt. → `00b1856`
- **E:** Prompts: Tests prüfen Verhalten, Design-Verträge bleiben konsistent. → `4bcafb2`

### P6 Deployment
**Ja**, und P6 hat einen echten Fehler gefunden: Die Datenbank lag fest in `habits.db` statt auf dem Volume. P6 fragte nach, und die Lösung war `HABITS_DB_PATH`. Von Hand nachgewiesen: Gewohnheit anlegen, abhaken, Neustart, `down`/`up`, und die Daten liegen weiter in `/data/habits.db`. Die Vorschau lief lokal auf Port 8002.

### P7 Maintenance: wöchentlicher Joker
**Funktioniert. Der Ablauf hat aber vier Lücken in aise gezeigt, die ich direkt behoben habe:**

- **Requirements:** REQ-5/REQ-6 angepasst (Joker, Woche ab Montag, wirkt rückwirkend, wird nicht gespeichert).
- **Design:** neue Entscheidung D-31.
- 🐞 **Code:** Der Code-Agent antwortete korrekt: „the approved design must change first“, weil `longest_streak()` keinen `today`-Parameter hatte. Die Karte bot aber **Approve** an, und der Schritt galt als erledigt, ohne dass sich Code geändert hatte. Jetzt zeigt die Karte „The design must change first“, und **„Ask the design to change“** schickt die Begründung mit einem Klick an das Design. Das spätere „Update the code“ wiederholt den aufgeschobenen Auftrag. → `48d36ad`
- **Tests:** Ein fehlender Joker in `current_streak` wurde per „Send to code“ behoben.
- 🐞 **Tests:** Die neu erzeugte Suite rief in einer Hilfsfunktion `HabitRepository()` ohne den nötigen Pfad auf, dadurch scheiterten 10 Tests schon beim Aufbau.
  - **Neu:** Generierte Tests werden mit mypy gegen den Produktcode geprüft. Beim Entwurf geht der Fehler in die Reparatur, bei einer Revision in die automatische Korrektur, ohne Testlauf. → `a491e44`
  - Die neue Prüfung fand nebenbei auch in aises eigenen Testdaten ein Attribut `task.done`, das es gar nicht gibt.
- 🐞 **Tests:** Die Diagnose nannte den Testfehler samt Korrektur, trotzdem sollte man sie abtippen. Jetzt gibt es **„Let aise fix the tests“**, und ein Klick hat alle 10 in einem Durchgang korrigiert. → `0ff165e`
- **Deployment:** neu erzeugt, der Lauf von aise ist bestanden. Im neu gebauten Container geprüft:
  - Mo, Di, *Mi verpasst*, Do, Fr: Streak 5
  - Mo, *Di und Mi verpasst*, Do: Streak 1
- 🐞 **Abschluss:** Der Änderungsbericht nennt Code, Tests und Deployment „unaffected: still approved“, obwohl 42 Dateien geändert wurden. Grund: Diese Phasen wurden über die Buttons auf ihren eigenen Seiten aktualisiert und waren beim „Continue“ schon approved. Continue erfasst jetzt die Commits der Phase seit dem Start des Changes. → `cbb533b`
  - Der Bericht von CHG-1 ist **bewusst unverändert** geblieben, als Beleg für den Fehler.

---

## Offene Punkte (nicht behoben)

- **Laufzeit von P5:** Ein voller Lauf mit Diagnose dauert 10–25 Minuten. Die neuen Typprüfungen sparen Läufe, beschleunigen aber nicht den Lauf selbst.
- **Warnungen in P4/P6:** Es bleiben rund 20 Warnungen offen, zum Beispiel `os.environ` statt `dict` oder eine oberflächliche Restart-Probe. Sie blockieren bewusst nicht.
- **Joker in der Oberfläche:** Die App zeigt nicht an, dass ein Joker verbraucht wurde. Das ist laut Anforderung so gewollt, man sieht ihn nur an einem Streak, der nicht abbricht.
- **Bedienung bei Changes:** Wer eine Phase über ihre eigene Seite aktualisiert statt über Maintenance → Continue, umgeht die Schrittführung von P7. Der Bericht stimmt jetzt, aber die Oberfläche könnte stärker auf Continue hinweisen.

## Zusammenfassung

Der Habit Tracker ist durch alle sieben Phasen gegangen, und die Tests haben vier echte Produktfehler gefunden (drei in P5, einer in P6). Die meisten Stopps kamen aber von aise selbst: zu strenge Prüfungen und fehlende deterministische Prüfungen. Die wichtigste Erkenntnis ist, dass **deterministische Prüfungen (mypy) vor das LLM-Urteil gehören**. Seit A–E und der Typprüfung der Tests behebt aise solche Fehler, bevor ein langer Lauf startet. Wo die Diagnose schon weiss, was zu tun ist (Design zuerst, Testfehler, Prüffehler), reicht jetzt ein Klick statt Abtippen.
