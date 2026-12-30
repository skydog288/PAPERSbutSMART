# PAPERSbutSMART – Hinweise für Claude

Selbst gehostete private Haushaltsverwaltung (Flask + SQLite, Docker) für zwei Personen im Navy/Orange-Design
(Navy `#1F3A5F`, Orange `#F28C28`).

**Module:** Haushalt (core), Verträge & Fristen, Konten & Karten, Arbeit & Einkommen, Versicherungen und
Notfallordner stehen in `app/app.py`. Eigene Dateien haben: Immobilien (`app/immobilien.py`), KFZ (`app/kfz.py`),
Rechnungen (`app/rechnungen.py`), Altersvorsorge (`app/altersvorsorge.py`), Haushaltsbuch (`app/haushaltsbuch.py`). Der Mailversand liegt in `app/mail_modul.py`,
automatisches Backup und Papierkorb in `app/wartung.py`, Kündigungsschreiben und Beitragsverlauf in `app/vertrag_extras.py`.
**Geplant:** Zählerstände aus Home Assistant, Status für Home Assistant.

**Docker:** `Dockerfile` baut nur den Ordner `app/` ins Image (`.dockerignore` hält Daten, Tests und `.env` heraus).
Eigene Einstellungen stehen in `.env` (nicht eingecheckt), Vorlage `.env.example`; `docker-compose.yml` liest sie
mit `${NAME:-Voreinstellung}` ein. Neue Umgebungsvariablen in **beiden** Dateien und im README ergänzen.
Ein Tag `v<APP_VERSION>` (z. B. `v1.11.1`) veröffentlicht über `.github/workflows/docker-image.yml` ein fertiges
Image unter `ghcr.io/<dein-github-name>/papersbutsmart`.

Neue Module mit wichtigen Daten auch im Notfallordner (`notfallordner()` + Vorlage) ergänzen.
Der Betreiber ist **kein Programmierer** – Erklärungen, Commit-Messages, PR-Texte,
Oberfläche und Doku auf **Deutsch** und ohne Fachjargon.

## Arbeitsablauf (verbindlich)

1. **Nie direkt auf `main` committen.** Jede Änderung auf einem eigenen Branch:
   `feature/<kurzname>`, `fix/<kurzname>`, `doku/<kurzname>` oder `einrichtung/<kurzname>`.
2. Vor dem Push `python tests/smoke_test.py` und `python tests/datenschutz_check.py` ausführen – beide müssen bestehen.
   Neue Funktionen bekommen passende Prüfungen in `tests/smoke_test.py`.
3. Pull Request gegen `main` mit ausgefüllter Vorlage (`.github/pull_request_template.md`).
4. Der Betreiber prüft und führt zusammen („Squash and merge“). Danach auf dem Server
   `git pull && docker compose up -d --build`.
5. `APP_VERSION` in `app/app.py` erhöhen, wenn sich für Benutzer etwas ändert.

## Keine persönlichen Daten im Repo (verbindlich)

Das Repo kann irgendwann öffentlich werden. Darum **nie** echte Namen, Adressen, Domains, Subdomains,
IP-Adressen, E-Mail-Adressen, Telefonnummern, IBANs, Vertrags-/Kundennummern, Arbeitgeber, Anbieter des
Betreibers, Benutzernamen, Hostnamen oder Beschreibungen der privaten Infrastruktur in Code, Doku, Tests,
Commit-Messages, PR-Texte oder Branch-Namen schreiben. Stattdessen:
- Domains/Mail: `example.com`, `beispiel.de`, `*.test` (z. B. `https://haushalt.example.com`, `portal@example.com`)
- Personen: „Max Mustermann“, „Erika Mustermann“; IBAN nur das Muster `DE89370400440532013000`
- Server/IP: `paperless:8000`, `<server>`, `<dein-github-name>`
`python tests/datenschutz_check.py` prüft das automatisch (läuft auch auf GitHub). Eigene Suchbegriffe
(z. B. echte Namen) gehören in die **nicht** eingecheckte Datei `.datenschutz-sperrliste` (eine Zeile je Begriff).

### Veröffentlichen (Repo auf „public“ stellen)
Gelöschte Angaben stehen weiter in der **Git-Historie** – mit dem Repo wird auch sie öffentlich.
`python tests/datenschutz_check.py --historie` prüft alle früheren Versionen und Commit-Texte.
Findet die Prüfung etwas, das Repo nicht einfach umschalten, sondern mit neuer Historie veröffentlichen
(neues, leeres Repo mit einem einzigen Start-Commit des aktuellen Stands). Alte Pull Requests, Branches und
Actions-Protokolle des bisherigen Repos werden dabei nicht mit veröffentlicht.

## Technische Regeln

- **Content-Security-Policy:** kein Inline-JavaScript, keine `style=`-Attribute und kein `<style>` in
  Portal-Seiten. JS gehört nach `app/static/app.js`, CSS nach `app/static/style.css`.
- **Symbole** in Vorlagen nur über `{{ '🗓' | symbol }}` (Liste in `app/symbole.py`, Bilder in `app/static/symbole.svg`),
  Fristenlisten nur über `fristen_liste()` aus `app/templates/_fristen.html`. Orange nur für das, was zu tun ist.
- Jedes Formular mit `POST` braucht `<input type="hidden" name="csrf" value="{{ csrf_token() }}">`.
- Neue Felder/Tabellen über `ALL_ENTITIES` (`F(...)`) – die Datenbank wird beim Start automatisch migriert.
  Spalten nie löschen oder umbenennen (Bestandsdaten!).
- Neue Module: Eintrag in `MODULES`, `PERM_LABELS`, ggf. `RECHTE_VORLAGEN` und eine Mail-Kategorie in
  `mail_modul.KATEGORIEN`. Größere Module als eigene Datei nach dem Vorbild von `app/rechnungen.py`
  (Konstante `MODUL`, `ENTITY_NAMEN`, `entities()`, `register()`): in `app.py` importieren und in
  `ERWEITERUNGEN` eintragen. Dann ruft `app.py` automatisch auf, was die Datei hat: `anreichern(ctx)`,
  `fristen(ctx, add)` (Fristen erscheinen so in Übersicht, Kalender-Abo und Mails), `computed()`,
  `row_class()`, `list_kacheln()` (Summen über der Liste), `list_auswertung()` (eigene Vorlage über der Liste), `detail_extra()` (kommt in der Detailseite als `extra[DETAIL_KEY]` an, Standard `MODUL`),
  `after_save()`, dazu `BELEG_ENTITIES`, `BILD_ENTITIES`, `COMPUTED_LABELS`, `PAPERLESS_SUCHE`, `CASCADE`.
- **„nur für mich“:** Jede neue Haupttabelle mit persönlichen Daten bekommt das Feld
  `F("sichtbarkeit", …, options=SICHTBARKEIT)`. `owner_id` setzt `entity_edit` automatisch.
  `load_all()` filtert private Einträge anderer heraus, `row_level()` sperrt Direktzugriffe – niemals
  Tabellen an diesen beiden Stellen vorbei direkt für die Anzeige lesen.
  Gelöscht wird über `entity_delete` (legt alles in den Papierkorb; abhängige Tabellen in `CASCADE` eintragen).
  Beim Löschen privater Einträge `audit_verbergen()` aufrufen; Protokolltexte ohne Datensatz-Nummer dürfen keine
  Namen aus privaten Einträgen enthalten.
- Weiterleitungen auf Adressen aus Formularen oder Links nur über `intern()`, Texte in CSV-Dateien über `csv_text()`.
- **Keine Passwörter speichern** – dafür gibt es Bitwarden (Feldtyp `url` mit Link zum Tresor-Eintrag).
  Links nur über den Filter `safe_url` ausgeben (nur http/https).
- Geheimnisse, falls doch nötig, nur als Feldtyp `secret` (Fernet-verschlüsselt). Nie `*.key`, `*.db`
  oder `data/` committen.
- Rechte immer prüfen: `need(entity, level, row)` bzw. `mod_level(modul)`.
  `build_context()` liefert in `data` nur Bereiche mit Leserecht. `names`/`by_id` enthalten auch die übrigen: daraus höchstens
  den Namen zeigen, nie Beträge oder Adressen. Passwort und 2FA des eigenen Kontos nur mit dem aktuellen Passwort ändern.
