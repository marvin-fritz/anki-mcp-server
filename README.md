# Anki MCP Server

Lokaler Python-MCP-Server für überprüfbare Anki-Karten mit Claude Desktop und AnkiConnect.

## Voraussetzungen

- Python 3.10+
- Anki Desktop
- AnkiConnect (Add-on-Code `2055492159`)
- Claude Desktop

## Installation

```bash
git clone https://github.com/marvin-fritz/anki-mcp-server.git
cd anki-mcp-server
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Installiere AnkiConnect über **Werkzeuge → Erweiterungen → Erweiterungen herunterladen**, starte Anki neu und lasse Anki während der Nutzung geöffnet.

Beim ersten bestätigten `add_cards`-Aufruf legt der Server automatisch den
sprachunabhängigen Notiztyp `Alpha Anki Basic` mit den Feldern `Front` und
`Back` an. Vorhandene lokalisierte Typen wie `Einfach` werden weder verwendet
noch verändert. `preview_cards` erzeugt keinen Notiztyp und bleibt
nebenwirkungsfrei.

## Server starten

```bash
.venv/bin/python server.py
```

Der Server verwendet stdio; ohne MCP-Client bleibt der Prozess deshalb wartend.

## Claude Desktop konfigurieren

```json
{
  "mcpServers": {
    "anki": {
      "command": "/ABSOLUTER/PFAD/anki-mcp-server/.venv/bin/python",
      "args": ["/ABSOLUTER/PFAD/anki-mcp-server/server.py"]
    }
  }
}
```

Ersetze `/ABSOLUTER/PFAD/anki-mcp-server` durch den tatsächlichen absoluten
Pfad zu deinem geklonten Repository. Claude Desktop danach vollständig
beenden und neu starten.

## Tools

- `check_anki_connection`
- `list_decks`
- `create_deck`
- `search_cards`
- `check_duplicates`
- `get_deck_context`
- `preview_cards`
- `add_cards`
- `update_cards`

Die drei Analyse-Tools lesen ausschließlich vorhandene Anki-Daten. Nur
`create_deck` sowie bestätigte `add_cards`- und `update_cards`-Aufrufe schreiben
nach Anki.

## Kontext-, Prüf- und Vorschau-Workflow

1. Mit `get_deck_context` Stil, vorhandene Inhalte und häufige Tags lesen.
2. Karten erzeugen und mit `check_duplicates` auf Überschneidungen prüfen.
3. Auffällige Treffer bei Bedarf mit `search_cards` genauer untersuchen.
4. Ausschließlich `preview_cards` aufrufen.
5. Vorschau, Duplikathinweise und Formelwarnungen prüfen.
6. Ausdrückliche Nutzerbestätigung abwarten.
7. Erst danach `add_cards` aufrufen.

## Bestehende Karten bearbeiten

Mit `search_cards` oder `get_deck_context` ermittelt Claude zuerst die
`note_id` der gewünschten Karte. `update_cards` kann anschließend Front, Back
und Tags von bis zu 100 Notizen ändern. Nicht angegebene Eigenschaften bleiben
erhalten; `tags: []` entfernt ausdrücklich alle Tags.

Claude darf `update_cards` erst nach ausdrücklicher Bestätigung aufrufen.
Fehlerhafte Formelbegrenzungen werden vor dem Schreiben der betroffenen Notiz
abgelehnt. Halte die Zielnotiz während der Änderung nicht im Anki-Browser zur
Bearbeitung geöffnet, da AnkiConnect sie sonst möglicherweise nicht sichtbar
aktualisiert.

Ein Stapel ist nicht transaktional: Erfolgreiche Änderungen werden bei einem
späteren Fehler nicht zurückgerollt. AnkiConnect kann außerdem Felder ändern,
bevor das Aktualisieren der Tags fehlschlägt, und rollt diese Felder dann nicht
zurück. Das Ergebnis meldet erfolgreiche und fehlgeschlagene Notizen getrennt.

## Suche und Duplikatprüfung

`search_cards` durchsucht ausschließlich Notizen vom Typ `Alpha Anki Basic`
und kann die Suche auf ein Deck begrenzen. `check_duplicates` vergleicht die
normalisierte Vorderseite jeder neuen Karte lexikalisch mit vorhandenen
Vorderseiten. Identischer normalisierter Text wird als `exact`, eine Ähnlichkeit
ab `0.78` als `similar` und alles andere als `unique` klassifiziert. Pro Karte
werden höchstens fünf Treffer zurückgegeben.

Die Ähnlichkeitsprüfung ist eine schnelle, nachvollziehbare Entscheidungshilfe,
keine semantische Garantie. Sie verwendet keine Embeddings, keine externe API
und keine zusätzliche Datenbank. Bei mehr als 5000 passenden Notizen begrenzt
der Server die Analyse und weist im Ergebnis mit `truncated` und einer Warnung
darauf hin.

## Formeln und LaTeX

Inline: `\( ... \)`

Block: `\[ ... \]`

Klassisches Anki-LaTeX inline: `[$] ... [/$]`

Klassisches Anki-LaTeX als Block: `[$$] ... [/$$]`

Backslashes werden unverändert gespeichert. Unpaarige oder falsch angeordnete
Formelbegrenzer aller vier Formen erzeugen Warnungen, blockieren Vorschau und
Speicherung aber nicht. Die Warnungen sollten deshalb vor dem Speichern geprüft
und die Begrenzer bei Bedarf korrigiert werden.

## Beispielprompts

> Erstelle 20 kurze Anki-Karten zum Black-Scholes-Modell. Deck: Studium::Finance. Niveau: Bachelor. Verwende Formeln und zeige zuerst nur eine Vorschau.

> Erstelle 10 Karten zum Newtonverfahren mit Formeln im Format \[ ... \]. Erst Vorschau, nicht direkt speichern.

## Tests

```bash
python -m pytest -v
```

Manueller Test: Anki öffnen, `check_anki_connection` ausführen, eine Formelkarte
mit `preview_cards` prüfen und nach Bestätigung mit `add_cards` speichern. Beim
ersten Speichern muss der Notiztyp `Alpha Anki Basic` erscheinen. Anschließend
die Felder `Front`/`Back` und die MathJax-Darstellung in Anki kontrollieren.

## Troubleshooting

- **AnkiConnect nicht erreichbar:** Anki öffnen, Add-on-Installation prüfen und Port `8765` kontrollieren.
- **Claude sieht keine Tools:** absolute Pfade prüfen und Claude Desktop vollständig neu starten.
- **Formelwarnung:** öffnende und schließende Begrenzer korrigieren; der Server verändert Formeln nicht automatisch.
- **Duplikatfehler:** Die Karte existiert bereits; Inhalt anpassen oder vorhandene Karte verwenden.

## Sicherheit

Der Server akzeptiert ausschließlich die lokale AnkiConnect-Adresse
`http://localhost:8765`. `preview_cards` führt keine Netzwerk- oder
Schreiboperation aus. `search_cards`, `check_duplicates` und
`get_deck_context` greifen nur lesend auf Anki zu. Karten werden erst nach
ausdrücklicher Bestätigung mit `add_cards` gespeichert oder mit `update_cards`
bearbeitet.

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).
