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
- `preview_cards`
- `add_cards`

## Sicherer Vorschau-Workflow

1. Karten erzeugen.
2. Ausschließlich `preview_cards` aufrufen.
3. Vorschau und Formelwarnungen prüfen.
4. Ausdrückliche Nutzerbestätigung abwarten.
5. Erst danach `add_cards` aufrufen.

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
Schreiboperation aus. Karten werden erst nach ausdrücklicher Bestätigung mit
`add_cards` gespeichert.

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).
