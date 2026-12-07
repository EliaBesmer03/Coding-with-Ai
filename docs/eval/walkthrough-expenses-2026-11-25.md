# Walkthrough „Expenses“ (P1–P7): Feedback

**Projekt:** Web-App für Ausgaben mit Betrag, Kategorie und Datum. Sie zeigt eine Liste und die Summe pro Kategorie und Monat, die Daten bleiben über Neustarts erhalten (SQLite).
**Wartungsauftrag (P7):** „Expenses can be marked as recurring every month.“
**Zeitraum:** 24.–25.11.2026 · Modell: `openrouter/deepseek/deepseek-v4.1-flash-1017`
**Ergebnis:** Alle Phasen sind approved, CHG-1 ist abgeschlossen (`done`). Die App läuft mit Docker Compose.
**aise-Fixes:** 18 Commits auf Branch `walkthrough-expenses`, jeweils mit fehlschlagendem Test vorab. Am Ende liefen alle Checks durch (pytest 1429 passed, ruff, mypy). Der Branch ist noch nicht in `main`.

Vorgehen wie abgemacht: Bei jedem Fehlschlag und jedem „needs input“ habe ich `.aise/workflow.json`, `.aise/conversations/<phase>.jsonl` und `design/design.json` gelesen. Danach habe ich die Ursache einer von drei Gruppen zugeordnet: Artefakt, Design oder Fehler in aise.

---

## Ergebnisse pro Phase

### P1 Requirements: Stellt aise echte Rückfragen?
**Ja.** aise hat eine blockierende Frage gestellt, die Speicherung. Weitere offene Punkte standen als „Open questions“ im Dokument und wurden später beantwortet.

- 🐞 Antworten im Chat auf offene Fragen im *Dokument* wurden abgelehnt („nothing to answer“), solange die Phase `in_review` war. → `45f0a82`
- 🐞 Nach einer Änderung lud der offene Tab nicht neu, man musste den Tab nochmals anklicken. → `87a119d`
- 🐞 Safari hat alte Versionen von `app.js`/`app.css` aus dem Cache geladen, auch Cmd+Shift+R half nicht. Jetzt hängt an diesen Dateien ein Inhalts-Hash. → `4a573f7`

### P2 Design: DB-Komponente, Container-Knoten, jede Komponente einem Knoten zugeordnet?
**Ja**, alle drei Punkte sind erfüllt. Allerdings gab es einen Zyklus Core ↔ Storage, den P2 durchgelassen hat. Erst P4 hat ihn abgelehnt. Behoben per Proposal mit einer neuen Komponente `DomainModel`.

- 🐞 Komponenten-Zyklen werden jetzt schon in P2 als Fehler gemeldet. → `b41ef86`

### P3 Designänderung als Proposal
**Funktioniert.** Die geplante Änderung, eine Klasse Category, gab es schon. Ich habe deshalb „optionale Notiz“ genommen.

- 🐞 Klick auf ein Diagramm-Element öffnete kein Kommentarfeld. Mermaid stellt den Element-IDs ein Präfix `mermaid-<n>-` voran, das aise nicht erkannt hat. → `7588904`

### P4 Code: Läuft es beim ersten Versuch durch?
**Nein, erst beim dritten Versuch** (der erste brach nach etwa 9,5 min ab). Beide Abbrüche kamen von zu strengen Prüfungen in aise, nicht von schlechtem Code:

- 🐞 `component-import`: Der Entry-Point (Composition Root) durfte keine Komponenten importieren, die er nur indirekt erreicht. → `9260a7b`
- 🐞 `sequence-call`: Aufrufe an Klassen, die nur indirekt erreichbar sind, galten als Fehler. → `b744c16`

### P5 Tests: Findet der Systemtest echte Defekte? Wie lange dauert es?
**Ja, echte Defekte wurden gefunden.** Dauer etwa **18,5 min** bis zum ersten Ergebnis. Gefunden wurden:
- fehlender `db_path`
- `Expense.id` als frozen, obwohl die ID erst beim Speichern entsteht
- `category.key` ohne `()`
- ein Fehler bei `money.amount`

Daneben gab es mehrere Testfehler, die über Revisionen korrigiert wurden. Am Ende waren 34/34 grün.

- 🐞 Ein Testmodul, das sich nicht importieren lässt, hat den ganzen Lauf gestoppt. → `a3f63d2` (`--continue-on-collection-errors`)
- 🐞 Bei Collection-Fehlern hat die Diagnose keinen Traceback bekommen. → `917be4b`
- 🐞 Nach einem angenommenen Code-Fix wurde eine Test-Revision als „stale“ abgelehnt, und die Vorschau sagte „This option no longer applies“. → `8e0014e`, `150e4b7`
- 🐞 Der Snapshot des Quellcodes enthielt `__pycache__`/`.pyc`, was einen UnicodeDecodeError auslöste. → `c37e1f1`
- ⚠️ Eigener Fehler: Ich hatte eine „lazy“ DB-Initialisierung vorgeschlagen. Der Code-Agent hat das zu Recht abgelehnt, weil es D-12 widerspricht. Gelöst wurde es mit einem Import innerhalb der Test-Fixture.

### P6 Deployment: Compose mit Readiness, Probes, Restart, SQLite auf dem Volume? Läuft `docker compose up` lokal?
**Ja.** Dauer etwa **5 min**, alle Stufen grün. Zusätzlich habe ich von Hand geprüft, dass die Daten erhalten bleiben: POST, dann Neustart, dann `down`/`up` auf dem Volume. Dazu lief eine Vorschau lokal auf Port 8001. TLS wurde als Abweichung akzeptiert (nur HTTP).

- 🐞 P6 hat gefragt, wohin die DB geschrieben wird. Den Namen der Umgebungsvariable hat es nicht erkannt, weil der Code ihn über eine Modulkonstante liest (`os.environ.get(_DB_PATH_ENV, …)`). → `300d499`
- ⚠️ Offene Warnungen:
  - Die Restart-Probe ist oberflächlich.
  - Es gibt keine POST-Probe.
  - `.env` aus dem README ist nicht verdrahtet.

### P7 Maintenance: „recurring every month“
**Funktioniert, war aber mühsam.** aise hat den Auftrag korrekt als `additive / minor` eingestuft und vier sinnvolle Rückfragen gestellt:
- Wie wird es gerechnet? → nur projiziert, keine Kopien
- Kann man es stoppen? → nein, wegen CON-3
- Wann setzt man das Flag? → nur beim Erfassen
- Welcher Monatstag zählt? → Antwort: jeder spätere Monat, unabhängig vom Tag

Ablauf:
- **Requirements:** REQ-9 neu, REQ-1/4/5/6/7 und CON-3 angepasst. Eine Revision hatte eine Regel aus REQ-2 gelöscht (12.345 ablehnen), ein zweites Revise hat sie wiederhergestellt.
- **Design:** neue Entscheidung D-22: `recurring` ist eine Spalte, `find_by_month` projiziert.
- **Code:** Migration der bestehenden DB per `ALTER TABLE`.
- **Tests:** 4 Anläufe, siehe unten. Ergebnis 48/48 grün, die neuen Fälle sind abgedeckt:
  - zählt im eigenen und in späteren Monaten, nicht in früheren
  - steht nur einmal in der Liste
  - Flag bleibt nach Neustart erhalten
  - kein Edit/Delete/Stop
- **Deployment:** Nur der Trace-Kopf hat sich geändert (D-22), deterministisch und ohne Modell. Von Hand nachgewiesen:
  - Das alte Volume wird beim Start migriert, die alte Ausgabe behält `recurring = 0`.
  - Die neue wiederkehrende Ausgabe zählt ab ihrem Monat.

Fehler in aise, die in P7 gefunden wurden:
- 🐞 Der Maintenance-Tab hat das Ergebnis von Hintergrundaktionen nicht angezeigt (Banner, aber kein Neuladen). → `38a730e`
- 🐞 Eine Entscheidung durfte keine Requirement-ID in `elements` nennen („REQ-6 does not exist“). Der Design-Agent hat darauf korrekte Verweise entfernt. → `e8dd87f`
- 🐞 Ein Testplan mit Szenarien *und* Nebenfragen wurde als ungültig verworfen (StructuredOutputError). → `d751193`
- 🐞 Der P6-Report speichert die Antworten der Probes, also HTML mit `<!-- @trace … -->`, abgeschnitten mitten in der Zeile. P5 hat das als kaputte Trace-Tags gelesen und 6 Fragen gestellt, die niemand lösen konnte. → `97edf91`
- 🐞 Der `shared-state`-Befund hat die Variable nicht genannt. Der Repair-Agent hat deshalb `_VOID_TAGS = {...}` stehen lassen. Jetzt nennt der Befund Variable und Zeile und schlägt `frozenset`/`tuple` vor, beide sind auch erlaubt. → `97edf91`
- 🐞 Bei einem Collection-Fehler (Node-ID `datei::modul`) bekam die Diagnose weder die Testdatei noch den Code. Sie hat dann einen Testfehler als „environment“ eingestuft. → `02ff61b`

---

## Offene Punkte (nicht behoben)

1. **Ersatzmodell wirkungslos.** `gpt-6.2-sol` steht in `config/models.toml` als Ersatz, aber die Guardrail im OpenRouter-Workspace blockiert es („Model blocked by guardrail“). Als DeepSeek hing, ist der Test-Writer deshalb ganz ausgefallen. Entweder gibt der Workspace-Admin das Modell frei, oder es kommt aus der Liste.
2. **Hängende Modellaufrufe dauern sehr lange.** Mit `timeout_s = 1200` und `retries_per_model = 2` blockierte ein einzelner Agenten-Aufruf fast 2 Stunden. Im UI steht währenddessen nur „model_call“. Vorschlag: kürzerer Timeout für Schreibaufgaben, und im UI anzeigen, wie lange der Aufruf schon läuft.
3. **Test-Vorschläge werden ungetestet angezeigt.** Erst beim Accept zeigt sich, dass sie rot sind („selected test revision run did not pass“). Dann muss man den ganzen Vorschlag verwerfen. Nach dem Discard beginnt der Editor wieder bei der alten Datei, eine Teilreparatur geht also verloren. Vorschlag: den Vorschlag vor dem Anzeigen laufen lassen und das Ergebnis mitliefern.
4. **Continue in P7.** Ein Schritt gilt als „done“, auch wenn die Phase nur mit Fragen oder einem Fehler endete. Continue wartet dann auf ein Approve, das so nie kommen kann. Den Schritt muss man über den Tab der Phase neu anstossen. Das funktioniert, ist aber nicht offensichtlich.
5. **Wiederkehrender Testfehler.** `expenses.web` baut beim Import die App und die SQLite-Datei im aktuellen Ordner (D-12). Der Test-Agent hat den Import zweimal wieder an den Anfang des Moduls gesetzt, und in der Sandbox darf der aktuelle Ordner nicht beschrieben werden. Ein Hinweis im Prompt des Test-Writers zu Seiteneffekten beim Import würde hier helfen.
6. **P6 prüft keine Migration.** Die Probes testen eine leere DB. Dass ein bestehendes Volume nach einer Schemaänderung migriert wird, habe ich von Hand nachgewiesen. Eine Probe mit „alter DB vom vorherigen Deployment“ würde das abdecken.
7. **Kleinere Punkte:**
   - Eine Requirements-Revision hat eine bestehende Regel stillschweigend gelöscht (REQ-2).
   - Code-Warnungen (`boundary-validation`: Money-Konstruktor, Typ des `recurring`-Flags) wurden angezeigt, haben aber nichts blockiert.

## Zusammenfassung

| Phase | Kriterium erfüllt? | Anläufe / Dauer | aise-Fixes |
|---|---|---|---|
| P1 | ✅ echte Rückfragen | 1 | 3 |
| P2 | ✅ DB und Container, alles zugeordnet (Zyklus erst später gefunden) | 1 + Proposal | 1 |
| P3 | ✅ Proposal | 1 | 1 |
| P4 | ❌ nicht beim ersten Versuch | 3 (≈ 9,5 min pro Lauf) | 2 |
| P5 | ✅ echte Defekte | ≈ 18,5 min + Revisionen | 5 |
| P6 | ✅ Compose, Probes, Volume, lokal lauffähig | ≈ 5 min | 1 |
| P7 | ✅ CHG-1 `done`, Migration funktioniert | Tests: 4 Anläufe | 5 |

Fazit: aise liefert am Ende in jeder Phase ein brauchbares Ergebnis. Die meisten Hindernisse kamen von zu strengen oder ungenauen Prüfungen in aise selbst und nicht von schlechten Artefakten. Ohne Eingriffe in aise wäre der Durchlauf mehrfach stecken geblieben: in P4, P5 und im Testschritt von P7. Die Fixes liegen auf `walkthrough-expenses` und sollten vor dem nächsten Durchlauf in `main`.
