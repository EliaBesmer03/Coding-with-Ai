# Plan: UI-Neustrukturierung von aise

Stand: 25.11.2026 · Status: **Etappen 0–7 umgesetzt** (Branch `ui-redesign`), Etappe 8 offen
Ziel: aise soll sich wie *eine* zusammenhängende Software bedienen. Man soll immer sehen, **wo man steht, was als Nächstes zu tun ist und wo man etwas schreibt.**

---

## 1. Ausgangslage: Was heute schwierig ist

Diese Punkte stammen direkt aus dem Walkthrough „Expenses“ (`docs/eval/walkthrough-expenses-2026-11-25.md`).

**Eingaben sind verstreut.** Es gibt 6 verschiedene Stellen, an denen man schreibt:

| Wo | Wofür | Problem |
|---|---|---|
| Chat rechts, mit Auswahl „Focus“ | fragen, ändern, Fragen beantworten | Man weiss nicht, ob die Nachricht etwas *ändert* oder nur fragt. Die Phase muss man im Dropdown wählen. |
| Rail links, Feld „What should change?“ pro Phase | Revision verlangen | sehr klein, nicht beim Artefakt, keine Rückmeldung wo das Ergebnis erscheint |
| Diagramm, Klick auf ein Element und dann Kommentarfeld | fragen oder ändern bei einem Element | kaum auffindbar, funktionierte bis zum Fix nicht |
| Maintenance-Tab, Feld „New change“ und Feld „Your answers“ | Wartungsauftrag und Antworten | eigene Logik, getrennt vom Chat |
| Tests-Tab, „Send to code“ | Diagnose an die Code-Phase geben | unklar, wann man das statt einer Test-Revision braucht |
| Datei-Editor („edit source“) | direkt schreiben | danach braucht es „Sync hand edits“, sonst merkt es aise nicht |

**Der nächste Schritt ist nicht sichtbar.** Fragen im Walkthrough waren zum Beispiel:
- „Wo schreibe ich das?“
- „Muss ich nicht Send to code?“
- „Was muss ich jetzt tun?“
- „Ich kann nicht auf Continue drücken.“

Status steht an mehreren Orten: Badge in der Rail, „proposal pending: show“, offene Fragen in der Rail, Diagnosen im Tab, Toast-Fehler. Nirgends steht als *eine* Aussage, was jetzt zu tun ist.

**Tabs passen nicht zu den Phasen.** Es gibt „Code, tests & deployment“ *und* „Tests“ *und* „Deploy“. Design-Refinement (P3) hat keinen eigenen Ort. Maintenance ist ein Tab, der quer über alle Phasen arbeitet.

**Lange Läufe bleiben stumm.** P5 dauert etwa 18 min, ein hängendes Modell bis zu 2 Stunden. Man sieht nur „model_call“ im Activity-Log, ohne Dauer und ohne Fortschritt.

**Fehler sind technisch.** Ein Beispiel ist `GateError: selected test revision run did not pass (failed)` als Toast. Dabei fehlt eine Erklärung, was passiert ist und was man jetzt tun soll.

**Im Wartungsmodus verliert man den Faden.** Ein Change läuft über 5 Phasen. Wo er gerade steht, sieht man nur im Maintenance-Tab. „Continue“ wartet manchmal auf etwas, das nie kommt.

---

## 2. Leitprinzipien

1. **Eine Phase, ein Bildschirm.** Jede Phase hat eine eigene Seite mit drei Teilen: Status oben, Artefakt in der Mitte, Gespräch rechts.
2. **Immer genau ein „nächster Schritt“.** Oben steht eine Karte mit Klartext und *einem* Hauptknopf, zum Beispiel „aise hat 2 Fragen. Beantworte sie unten.“ oder „Vorschlag bereit. Prüfen und annehmen.“
3. **Ein Eingabefeld pro Phase.** Man schreibt immer an derselben Stelle. Was die Nachricht bewirkt, wählt man sichtbar aus: *Fragen*, *Ändern* oder *Antworten*. Danach steht im Gespräch, was passiert ist.
4. **Direkt schreiben ist gleichwertig.** Jedes Artefakt hat „Bearbeiten“. Speichern zählt als eigene Änderung und wird automatisch erkannt. Einen Knopf „Sync hand edits“ braucht es nicht mehr.
5. **Feedback erscheint dort, wo man gefragt hat.** Antworten, Vorschläge mit Diff, Testläufe und Fehler erscheinen als Karten im Gespräch der Phase, in zeitlicher Reihenfolge.
6. **Ein Change ist ein sichtbarer Modus.** Ist ein Change offen, zeigt ein Banner alle seine Schritte. Der aktuelle Schritt führt direkt in die richtige Phase.
7. **Fehler in Klartext, mit Ausweg.** Jeder Fehler sagt, was passiert ist, ob man etwas tun muss, und bietet einen Knopf an, etwa „Erneut versuchen“ oder „Vorschlag verwerfen“.

---

## 3. Neues Layout

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ aise · Expenses                         CHG-1 offen: Schritt 4/5 (Tests) ▸   │  Kopf + Change-Banner
├───────────┬──────────────────────────────────────────┬───────────────────────┤
│ ① Anford. ✓│  NÄCHSTER SCHRITT                        │  Gespräch · Tests     │
│ ② Design  ✓│  ┌────────────────────────────────────┐  │                       │
│ ③ Code    ✓│  │ 3 Tests sind rot. aise sagt: Test-  │  │  du: Füge Tests für   │
│ ④ Tests   ●│  │ fehler, kein Code-Fehler.           │  │  REQ-9 hinzu …        │
│ ⑤ Deploy  ○│  │ [Korrektur anfordern]  Details ▾    │  │                       │
│ ─────────  │  └────────────────────────────────────┘  │  aise · Vorschlag     │
│ Wartung    │                                          │  ┌─────────────────┐  │
│ Verlauf    │  ARTEFAKT  [Plan] [Läufe] [Dateien]      │  │ 2 Dateien  Diff │  │
│            │  … Testplan, Läufe, Diagnosen …         │  │ [Annehmen][Verw.]│  │
│            │                                          │  └─────────────────┘  │
│            │                                          │  ⏳ test-writer 3:12   │
│            │                                          │  ┌─────────────────┐  │
│            │                                          │  │ (Fragen|Ändern)  │  │
│            │                                          │  │ …               │  │
│            │                                          │  └─────────────────┘  │
└───────────┴──────────────────────────────────────────┴───────────────────────┘
```

- **Links: Pipeline als Stepper.** Die Phasen erscheinen in Reihenfolge, je mit Symbol: ✓ approved, ● aktiv/zu prüfen, ? Fragen offen, ⟳ läuft, ⚠ stale, ○ nicht gestartet. Ein Klick öffnet die Phase. Darunter folgen Wartung und Verlauf.
  - Design-Refinement (P3) ist kein eigener Schritt, sondern der Revisions-Kreislauf *in* der Design-Phase. So entspricht es der Aufgabenstellung.
- **Mitte oben: „Nächster Schritt“.** Eine Karte, die aus dem Zustand berechnet wird (siehe Abschnitt 5). Sie enthält einen Hauptknopf und optional Details.
- **Mitte: das Artefakt der Phase**, mit Unter-Ansichten statt globaler Tabs:
  - Anforderungen: Karten · Quelltext
  - Design: Diagramme · Entscheidungen · Quelltext
  - Code: Dateibaum + Editor · Abweichung vom Design
  - Tests: Plan · Läufe · Diagnosen · Stärke
  - Deployment: Dateien · Prüfung · Selbst starten
- **Rechts: Gespräch der Phase.** Es zeigt die Unterhaltung dieser Phase, die Karten zu Vorschlägen und Läufen, die Fortschrittsanzeige und das Eingabefeld.
  - Ein zusätzlicher Faden „Projekt“ ist für Fragen über mehrere Phasen gedacht, zum Beispiel „Warum gibt es D-12?“.
- **Trace-Schublade.** Ein Klick auf `REQ-9`, `D-22`, `class:Expense` oder eine Codezeile mit `@trace` öffnet rechts eine Schublade. Sie zeigt die Kette Anforderung → Diagramm → Code → Test. Jedes Glied ist anklickbar und springt in die richtige Phase (C5).

---

## 4. Eingaben: ein Modell für alles

**Das Eingabefeld der Phase** hat drei sichtbare Modi:

| Modus | Bedeutung | Wirkung | Ergebnis im Gespräch |
|---|---|---|---|
| **Fragen** | „Warum …?“, „Was passiert wenn …?“ | ändert nichts | Antwortkarte |
| **Ändern** | „Mach X anders“ | Revision der Phase | Vorschlagskarte mit Diff und Annehmen/Verwerfen. Bei direkten Revisionen: Karte „geändert, bitte prüfen“ |
| **Antworten** | Nur sichtbar, wenn Fragen offen sind | Fragen erscheinen *einzeln* mit eigenem Antwortfeld. „Alle beantworten“ schickt sie zusammen ab. | Phase läuft weiter |

- **Kontext-Chips.** Ein Klick auf ein Element hängt einen Chip an das Eingabefeld, zum Beispiel `class:Expense` aus einem Diagramm, `REQ-3` aus einer Karte, eine Codezeile oder eine Diagnose. So ersetzt es das separate Kommentarfeld im Diagramm, „Send to code“ und die Focus-Auswahl.
- **Phasenübergreifende Wirkung wird angekündigt.** Ein Beispiel: Eine Testdiagnose ist eigentlich ein Codefehler. Dann bietet die Karte „An die Code-Phase geben“ an, und im Gespräch steht: „Das ändert den Code. Danach werden Tests und Deployment stale.“
- **Wartung.** Neue Changes entstehen im Projekt-Faden („Ich möchte …“). aise stuft ein, stellt Rückfragen im selben Faden und öffnet danach den Change-Modus.

**Direktes Schreiben:**
- **Anforderungen:** Inline-Bearbeitung einer Karte (Titel, Beschreibung, Akzeptanzkriterien) oder Quelltext.
- **Design:** Mermaid-Quelltext mit Live-Vorschau. Das gibt es schon, es wird aber direkt bei jedem Diagramm angeboten.
- **Code und Tests:** Editor.
- **Beim Speichern:**
  1. aise prüft sofort, ob die Änderung mit dem Rest zusammenpasst (Drift, Trace, Checks).
  2. Das Ergebnis erscheint als Karte im Gespräch, zum Beispiel: „Deine Änderung an `storage.py` weicht vom Klassendiagramm ab. [Design anpassen] [Code zurücksetzen] [So lassen]“
  3. So wird der Weg *Code ↔ Design* (C2) direkt im Ablauf sichtbar.

---

## 5. „Nächster Schritt“: die Regeln

Eine reine Funktion `next_step(project) -> NextStep` mit Titel, Erklärung, Hauptaktion und Zielphase. Sie lässt sich gut testen. Priorität von oben nach unten:

| Zustand | Karte | Hauptaktion |
|---|---|---|
| Agent läuft | „aise arbeitet: *test-writer* schreibt `tests/…` (3:12)“ | – (Abbrechen) |
| Letzter Lauf mit Fehler | Fehler in Klartext und Ursache | „Erneut versuchen“ oder passende Alternative |
| Offene Fragen | „aise braucht 2 Antworten“ | Antworten-Modus öffnen |
| Vorschlag wartet | „Vorschlag: 2 Dateien geändert“ + Wirkung | „Prüfen“ (scrollt zur Karte) |
| Tests rot | Diagnose zusammengefasst, Testfehler oder Codefehler | „Tests korrigieren“ oder „An Code geben“ |
| in Review | „Prüfe das Ergebnis und gib es frei“ + was sich seit der letzten Freigabe geändert hat | „Freigeben“ |
| stale | „Anforderungen haben sich geändert (REQ-9). Diese Phase muss nachziehen.“ | „Aktualisieren“ |
| Change offen, Schritt fertig | „Schritt 3/5 fertig. Weiter mit Tests.“ | „Weiter“ (springt in die Phase und startet sie) |
| Phase approved, nächste nicht gestartet | „Design ist freigegeben. Weiter mit Code.“ | „Code erzeugen“ |
| alles approved | „Alles freigegeben. Änderung starten?“ | Fokus auf Projekt-Faden |

Daraus folgt auch die Korrektur am **Change-Modus:**
- Ein Schritt gilt erst als erledigt, wenn die Phase approved ist.
- Ein Schritt, der mit Fragen oder Fehler endet, bleibt *aktiv*. Antworten oder ein neuer Versuch geschehen in der Phase.
- „Weiter“ heisst immer: „gehe zur Phase des aktuellen Schritts“.

---

## 6. Die Pipeline durchgespielt

Vorlage für den Akzeptanztest, auf dem Projekt „To-do“:

1. **Projekt anlegen.** Name und Beschreibung, danach landet man auf *Anforderungen*. Die Karte sagt: „aise erstellt Anforderungen …“ mit Fortschritt.
2. **P1 Rückfragen.** Karte „2 Fragen“, man beantwortet sie einzeln. Die Anforderungen erscheinen als Karten, Akzeptanzkriterien kann man inline bearbeiten.
   - Will man etwas ändern, nimmt man den Modus „Ändern“ mit dem Chip `REQ-3`. Ein Vorschlag mit Diff erscheint, man nimmt ihn an und gibt frei.
3. **P2 Design.** Diagramme sind gerendert, Entscheidungen daneben.
   - „Fragen“ mit dem Chip `D-4` beantwortet „Warum SQLite?“.
4. **P3 Refinement.** Klick auf `class:Task`, dann „Ändern“: „Task braucht ein Fälligkeitsdatum“. Der Vorschlag zeigt alle betroffenen Diagramme.
   - Alternativ: „Selbstprüfung“ als Nebenaktion. Ihre Befunde erscheinen als Karten.
5. **P4 Code.** Fortschritt pro Datei. Danach sieht man Dateibaum und Editor und eine Ansicht „Folgt dem Design“: Klassen und Aufrufe gegen die Diagramme.
6. **P5 Tests.** Plan → Läufe. Rote Tests stehen mit Diagnose im Gespräch. „Korrigieren“ erzeugt einen Vorschlag, **der vorher selbst getestet wurde** (Punkt aus dem Walkthrough). Danach annehmen, die Tests laufen, dann freigeben.
7. **P6 Deployment.** Dateien, Prüfung in Docker, „Selbst starten“ mit Befehl zum Kopieren und Link zur laufenden App.
8. **P7 Wartung.** Im Projekt-Faden: „Aufgaben sollen Prioritäten haben“. aise stuft ein, stellt Rückfragen, dann erscheint das Change-Banner. Jeder Schritt führt durch seine Phase, am Ende kommt der Change-Report.
9. **Code von Hand ändern.** Im Editor `service.py` ändern und speichern. Die Karte meldet die Abweichung vom Design, man klickt „Design anpassen“. Ein Vorschlag im Design folgt.

---

## 7. Umsetzung in Etappen

Der Stack bleibt FastAPI + Jinja + HTMX + SSE, mit CSP ohne Inline-Skripte (siehe `SPEC-web-shell.md`). Eine neue JS-Bibliothek wäre nur nach Rückfrage erlaubt, ist aber nicht nötig.

Arbeit auf dem Branch `ui-redesign`. Jede Etappe bleibt lauffähig, die Tests bleiben grün. Die alte Ansicht bleibt, bis Etappe 3 fertig ist.

| # | Etappe | Inhalt | Nachweis | Aufwand |
|---|---|---|---|---|
| 0 | Spezifikation | Diesen Plan als Nachtrag in `SPEC-web-shell.md` aufnehmen (Screens, Routen, Akzeptanzkriterien). Klären, was im Abschnitt „Entscheide“ offen ist. | Spec approved | S |
| 1 | `next_step` und Phasen-Seite | Reine Funktion `next_step` mit Tabellentests. Route `/p/{slug}/phase/{name}` mit Stepper, Karte und Artefakt. Die alten Tabs werden zu Unter-Ansichten. | Route- und Unit-Tests | M |
| 2 | Einheitliches Eingabefeld | Endpoint `POST /phases/{name}/message` mit `mode ∈ {ask, change, answer}` und optionalen Chips. Er leitet auf vorhandene Aktionen weiter (orchestrator ask, revise, answer_questions, comment, send-to-code). Gespräch pro Phase. Die alten Eingabestellen entfallen. | Route-Tests pro Modus | M |
| 3 | Karten im Gespräch | Vorschlag (Diff, Annehmen/Verwerfen), Testlauf, Diagnose, Fehler und Fortschritt als Karten im Gespräch. Der Fortschritt zeigt Agent, Schritt, Dauer und „Abbrechen“. Fehler werden in Klartext übersetzt (Tabelle GateError/ModelUnavailable/… → Text + Aktion). | Snapshot- und Route-Tests | M |
| 4 | Direktes Schreiben | Inline-Bearbeitung der Anforderungskarten. Editor bei jedem Diagramm und jeder Datei. Beim Speichern prüft aise automatisch (Drift/Checks) und zeigt eine Karte mit Ausweg. „Sync hand edits“ entfällt. | Tests für Edit → Karte | M |
| 5 | Change-Modus | Banner mit Schritten. Ein Schritt ist erst nach Approve erledigt. „Weiter“ springt in die Phase. Changes entstehen im Projekt-Faden. | Tests für Maintenance | S–M |
| 6 | Trace-Schublade | Kette Anforderung → Diagramm → Code → Test mit Sprüngen. Klick auf `@trace` im Editor. | Route-Tests | S |
| 7 | Test-Vorschläge vorher prüfen | Ein Vorschlag wird erst gezeigt, wenn sein Testlauf vorliegt. Das Ergebnis steht auf der Karte. | Agent-Tests | S |
| 8 | Abnahme | Browser-Checkliste (`docs/web-checklist.md`) neu. Den Durchlauf aus Abschnitt 6 mit To-do spielen. Der zählt gleich als kleiner Showcase für die Abgabe. | Checkliste + Walkthrough-Doku | M |

Grobe Schätzung: 6–8 Arbeitstage. Mit Blick auf die Präsentation am 7. oder 14.12. heisst das:
- **Etappen 1–3 sind der Kern.** Sie lösen das Problem „wo schreibe ich, was kommt als Nächstes“.
- **Etappen 4–7 nach Priorität.** Ist die Zeit knapp, verschieben sich 6 und 7.

---

### Umsetzungsstand (25.11.2026)

| # | Stand | Commit |
|---|---|---|
| 0 | Nachtrag in `SPEC-web-shell.md` (Abschnitt Screens) | `30c6dae` |
| 1–3 | Pipeline, Phasen-Seite mit „Next step“ (`web/nextstep.py`), Gespräch pro Phase mit Eingabefeld (Ask/Change/Answer), Chips, Klartext-Fehler (`web/explain.py`), Fortschrittskarte mit Timer; alter Chat, Revise-Feld und Kommentarbox entfernt | `30c6dae` |
| 4 | Nach dem Speichern: welche Phasen veraltet sind (mit Links) und Hinweis auf Code↔Design-Abgleich. Inline-Bearbeitung der Anforderungskarten noch offen (Quelltext-Editor vorhanden). | `a5ce5dd` |
| 5 | Change-Banner, Schritt erst nach Approve erledigt, Changes und Antworten im Projekt-Gespräch | `30c6dae` |
| 6 | Trace-Schublade mit Links zu den Phasen und „refer“ | `a5ce5dd` |
| 7 | Test-Vorschläge laufen vor dem Anzeigen; ein roter Vorab-Lauf steht auf dem Vorschlag, die Karte bietet „Discard“ | `a5ce5dd` |
| 8 | **offen:** Durchlauf mit echtem Modell (To-do), Abbrechen laufender Agenten (Entscheid 5: später) | – |

## 8. Entscheide (abgestimmt 25.11.2026: Empfehlungen übernommen)

1. **Gespräch pro Phase + Projekt-Faden** statt eines globalen Chats? *Empfehlung: ja.* Das Backend speichert Gespräche schon pro Phase (`.aise/conversations/<phase>.jsonl`).
2. **Automatisch weiter im Change-Modus?** Nach einem Approve startet der nächste Schritt sofort, statt auf „Weiter“ zu warten. *Empfehlung: nein, aber die Karte führt mit einem Klick dorthin.* Der Entwickler behält die Kontrolle, wie die Aufgabenstellung verlangt.
3. **Sprache der UI:** Englisch beibehalten (Code, Artefakte und Doku sind englisch)? *Empfehlung: Englisch.* Die deutschen Texte in diesem Plan dienen nur der Abstimmung.
4. **Alte Ansicht** nach Etappe 3 entfernen, oder bis zur Abgabe als Fallback behalten? *Empfehlung: entfernen.* Zwei UIs bedeuten doppelte Pflege.
5. **Abbrechen eines laufenden Agenten** (braucht Abbruch im Runner): mit in Etappe 3 oder später?
