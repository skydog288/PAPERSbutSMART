"""
Betrieb: automatisches Backup und Papierkorb.

Backup: einmal am Tag ein geprüftes Komplett-Backup in einen eigenen Ordner (/backup, in Docker über BACKUP_ZIEL
einstellbar). Vor jedem Update zusätzlich der Stand der alten Version. Klappt es nicht, gibt es jede Stunde einen neuen Versuch und einen Hinweis auf der Startseite.
Papierkorb: Gelöschte Einträge bleiben TAGE_PAPIERKORB Tage mit Fotos und Verknüpfungen wiederherstellbar.
"""
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import threading

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MONATE_BEHALTEN = 6    # zusätzlich zu den letzten Backups: der erste Stand jedes Monats
TAGE_PAPIERKORB = 30
NEUER_VERSUCH = dt.timedelta(hours=1)
AUTO_RE = re.compile(r"auto_(\d{4}-\d{2})-\d{2}_\d{6}(_vor_update)?\.zip")
BEHALTEN_OPTIONEN = [7, 14, 30, 60]
DEFAULTS = dict(backup_auto="1", backup_uhrzeit="03:00", backup_behalten="14", backup_letzter="", backup_fehler="",
                backup_versuch="")
_SPERRE = threading.Lock()


def _db():
    db = sqlite3.connect(P.DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def _set(db, k, v):
    db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))


def einstellungen(db):
    return {**DEFAULTS, **{r[0]: r[1] or "" for r in db.execute(
        "SELECT key, value FROM portal_settings WHERE key LIKE 'backup_%'")}}


# ---------------------------------------------------------------------------- Automatisches Backup
def ordner():
    """(Ordner, eigener Speicher?). /backup zählt nur, wenn dort wirklich ein Speicher eingebunden ist – sonst wären
    die Backups beim nächsten Update des Containers weg. Dann lieber in den Datenspeicher."""
    vorgabe = os.environ.get("BACKUP_DIR")
    if vorgabe:
        return vorgabe, True
    if os.path.ismount("/backup"):
        return "/backup", True
    return os.path.join(P.DATA_DIR, "backups"), False


def gleiches_laufwerk():
    try:
        return os.stat(ordner()[0]).st_dev == os.stat(P.DATA_DIR).st_dev
    except OSError:
        return False


def liste():
    """Automatische Backups, neuestes zuerst."""
    pfad = ordner()[0]
    out = []
    try:
        namen = sorted((n for n in os.listdir(pfad) if AUTO_RE.fullmatch(n)), reverse=True)
    except OSError:
        return []
    for n in namen:
        try:
            mb = os.path.getsize(os.path.join(pfad, n)) / 1024 / 1024
        except OSError:
            continue
        zeit = dt.datetime.strptime(n[5:22], "%Y-%m-%d_%H%M%S")
        out.append(dict(datei=n, mb=mb, zeit=zeit.strftime("%d.%m.%Y %H:%M")
                        + (" (vor dem Update)" if "_vor_update" in n else "")))
    return out


def _platzbedarf():
    n = os.path.getsize(P.DB_PATH)
    for o in P.BACKUP_ORDNER:
        for wurzel, _d, dateien in os.walk(os.path.join(P.DATA_DIR, o)):
            n += sum(os.path.getsize(os.path.join(wurzel, d)) for d in dateien)
    return n


def _aufraeumen(pfad, behalten):
    namen = [b["datei"] for b in liste()]
    monate = {}
    for n in namen:  # neuestes zuerst – übrig bleibt je Monat der erste Stand
        monate[AUTO_RE.fullmatch(n).group(1)] = n
    bleibt = set(namen[:behalten]) | {monate[m] for m in sorted(monate, reverse=True)[:MONATE_BEHALTEN]}
    for n in namen:
        if n not in bleibt:
            os.remove(os.path.join(pfad, n))


def backup_erstellen(behalten=14, vor_update=False):
    """Legt ein Komplett-Backup an und prüft es. Gibt den Dateinamen zurück, Fehler kommen als Ausnahme.
    vor_update: mit der Datenbank-Kopie, die beim Start der neuen Version angelegt wurde."""
    import zipfile
    with _SPERRE:
        pfad, _eigener = ordner()
        try:
            os.makedirs(pfad, exist_ok=True)
            frei = shutil.disk_usage(pfad).free
        except OSError as e:
            raise RuntimeError(f"Der Backup-Ordner ist nicht erreichbar ({e.strerror}).")
        if not os.access(pfad, os.W_OK):
            raise RuntimeError("Das Portal darf im Backup-Ordner nicht schreiben. Auf dem Server dem Ordner den "
                               "Besitzer 1000 geben: chown 1000:1000 <Ordner>")
        bedarf = _platzbedarf()
        if frei < bedarf * 1.1:
            raise RuntimeError(f"Zu wenig Platz im Backup-Ordner: gebraucht werden ca. {bedarf / 1024 / 1024:.0f} MB, "
                               f"frei sind {frei / 1024 / 1024:.0f} MB.")
        zeit = dt.datetime.fromtimestamp(os.path.getmtime(_update_kopie())) if vor_update else dt.datetime.now()
        name = f"auto_{zeit:%Y-%m-%d_%H%M%S}{'_vor_update' if vor_update else ''}.zip"
        ziel = os.path.join(pfad, name)
        tmp = ziel + ".tmp"
        try:
            P._komplett_zip(tmp, _update_kopie() if vor_update else None)
            with zipfile.ZipFile(tmp) as z:
                if z.testzip() is not None or "haushalt.db" not in z.namelist():
                    raise RuntimeError("Das Backup war nach dem Schreiben beschädigt.")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass  # Netzlaufwerke kennen oft keine Dateirechte
            os.replace(tmp, ziel)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        _aufraeumen(pfad, behalten)
        return name


def _behalten(cfg):
    n = P.to_int(cfg["backup_behalten"], 14)
    return n if n in BEHALTEN_OPTIONEN else 14


def backup_lauf():
    """Backup anlegen und Ergebnis merken. Gibt (Dateiname, Fehlertext) zurück."""
    db = _db()
    try:
        cfg = einstellungen(db)
        name, fehler = None, ""
        try:
            name = backup_erstellen(_behalten(cfg))
        except Exception as e:
            fehler = str(e) or type(e).__name__
        jetzt = dt.datetime.now()
        if name:
            _set(db, "backup_letzter", jetzt.isoformat(timespec="seconds"))
        _set(db, "backup_versuch", "" if name else (jetzt + NEUER_VERSUCH).isoformat(timespec="seconds"))
        _set(db, "backup_fehler", fehler[:500])
        db.commit()
        return name, fehler
    finally:
        db.close()


def backup_faellig():
    """Vom Planer jede Minute aufgerufen: Ist das heutige Backup dran? War der Server zur Uhrzeit aus, wird es
    später am Tag nachgeholt."""
    db = _db()
    try:
        cfg = einstellungen(db)
    finally:
        db.close()
    jetzt = dt.datetime.now()
    if cfg["backup_auto"] != "1" or cfg["backup_letzter"][:10] == jetzt.date().isoformat() \
            or jetzt.strftime("%H:%M") < cfg["backup_uhrzeit"] or cfg["backup_versuch"] > jetzt.isoformat():
        return False
    backup_lauf()
    return True


# Vor einem Update: Beim Start wird nur schnell die Datenbank kopiert, damit das Portal gleich da ist. Das Backup mit
# allen Fotos entsteht daraus kurz danach im Hintergrund (Fotos ändert ein Update nicht).
def _update_kopie():
    return os.path.join(P.DATA_DIR, ".vor_update.db")


def update_kopie_verwerfen():
    if os.path.exists(_update_kopie()):
        os.remove(_update_kopie())


def vor_update(portal):
    """Beim Start, bevor sich an der Datenbank etwas ändert: Lief zuletzt eine andere Version, den Stand kopieren.
    Klappt das nicht, startet das Portal trotzdem und meldet es auf der Startseite."""
    global P
    P = portal
    if not os.path.exists(P.DB_PATH):
        return
    db = _db()
    try:
        tabellen = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "users" not in tabellen:
            return
        alt = db.execute("SELECT value FROM portal_settings WHERE key='app_version'").fetchone() \
            if "portal_settings" in tabellen else None
        if (alt and alt[0] == P.APP_VERSION) or os.path.exists(_update_kopie()):  # noch offene Kopie nicht ersetzen
            return
        tmp = _update_kopie() + ".tmp"
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            P._db_snapshot(tmp)
            os.chmod(tmp, 0o600)
            os.replace(tmp, _update_kopie())
            if "portal_settings" in tabellen:
                _set(db, "backup_versuch", "")
        except (OSError, sqlite3.Error) as e:
            print(f"[Backup] Sicherung vor dem Update fehlgeschlagen: {e}", flush=True)
            if "portal_settings" in tabellen:
                _set(db, "backup_fehler", "Vor dem Update ließ sich der alte Stand nicht sichern. Bitte prüfen, ob auf "
                                          "dem Server noch Speicherplatz frei ist.")
        db.commit()
    finally:
        db.close()


def update_backup():
    """Vom Planer jede Minute aufgerufen: aus der Kopie von vor dem Update ein Komplett-Backup machen."""
    if not os.path.exists(_update_kopie()):
        return False
    db = _db()
    try:
        cfg = einstellungen(db)
        jetzt = dt.datetime.now()
        if cfg["backup_versuch"] > jetzt.isoformat():
            return False
        fehler = ""
        try:
            backup_erstellen(_behalten(cfg), vor_update=True)
            update_kopie_verwerfen()
        except Exception as e:
            fehler = str(e) or type(e).__name__
        _set(db, "backup_versuch", (jetzt + NEUER_VERSUCH).isoformat(timespec="seconds") if fehler else "")
        _set(db, "backup_fehler", fehler[:500])
        db.commit()
        return not fehler
    finally:
        db.close()


def planer():
    update_backup()
    backup_faellig()
    papierkorb_leeren()


def hinweise(admin):
    """Störungen für die Startseite: Liste von (Text, Endpunkt mit Details)."""
    db = P.get_db()
    out = []
    cfg = einstellungen(db)
    if admin and cfg["backup_fehler"] and (cfg["backup_auto"] == "1" or os.path.exists(_update_kopie())):
        letzter = P.fmt_date(cfg["backup_letzter"][:10]) if cfg["backup_letzter"] else "noch keins"
        out.append((f"Das automatische Backup klappt gerade nicht: {cfg['backup_fehler']} "
                    f"Letztes Backup: {letzter}. Das Portal versucht es jede Stunde neu.", "backup"))
    mail = P.mail_modul._settings(db)
    if mail["mail_fehler"] and P.mail_modul.konfiguriert(mail):
        if admin:
            out.append((f"Erinnerungsmails kommen gerade nicht an: {mail['mail_fehler']} "
                        "Das Portal versucht es jede Stunde neu.", "mail_settings"))
        else:
            out.append(("Erinnerungsmails kommen gerade nicht an. Bitte die Fristen hier im Portal ansehen, bis es "
                        "wieder klappt.", "calendar"))
    return out


# ---------------------------------------------------------------------------- Papierkorb
def ablegen(db, entity, row, kinder):
    """Eintrag mit allem, was daran hängt, in den Papierkorb legen. Löscht selbst nichts.
    kinder: Liste von (Tabelle, Spalte, Zeile) der mitgelöschten Einträge."""
    alle = [(entity, row["id"])] + [(t, z["id"]) for t, _s, z in kinder]
    daten = dict(zeile=row, kinder=[[t, s, z] for t, s, z in kinder], belege=[], bilder=[], bezuege=[])
    for e, i in alle:
        for tab in ("belege", "bilder"):
            daten[tab] += [dict(r) for r in db.execute(f"SELECT * FROM {tab} WHERE entity=? AND entity_id=?", (e, i))]
    for e2, ent2 in P.ALL_ENTITIES.items():
        for f in ent2["all_fields"]:
            if f["type"] == "ref" and f["ref"] == entity:
                daten["bezuege"] += [[e2, f["name"], r["id"], r["created"]] for r in db.execute(
                    f"SELECT id, created FROM {e2} WHERE {f['name']}=?", (row["id"],)) if (e2, r["id"]) not in alle]
    db.execute("INSERT INTO papierkorb (entity, titel, sichtbarkeit, owner_id, geloescht, username, daten) "
               "VALUES (?,?,?,?,?,?,?)",
               (entity, P.display_name(entity, row), row.get("sichtbarkeit"), row.get("owner_id"),
                dt.datetime.now().isoformat(timespec="seconds"), P.session.get("user", "-"), json.dumps(daten)))


def sichtbar():
    """Papierkorb-Einträge, die der angemeldete Benutzer auch vorher bearbeiten durfte."""
    out = []
    for r in P.get_db().execute("SELECT * FROM papierkorb ORDER BY id DESC"):
        r = dict(r)
        if r["entity"] in P.ENTITIES and P.row_level(r["entity"], r) >= 2:
            r["bis"] = (dt.datetime.fromisoformat(r["geloescht"]) + dt.timedelta(days=TAGE_PAPIERKORB)).date()
            r["daten"] = json.loads(r["daten"])
            out.append(r)
    return out


def _einfuegen(db, tab, zeile):
    """Zeile wieder eintragen – mit der alten Nummer, falls sie noch frei ist. Gibt die Nummer zurück."""
    spalten = {r[1] for r in db.execute(f"PRAGMA table_info({tab})")}
    z = {k: v for k, v in zeile.items() if k in spalten}
    if db.execute(f"SELECT 1 FROM {tab} WHERE id=?", (z.get("id"),)).fetchone():
        z.pop("id")
    return db.execute(f"INSERT INTO {tab} ({', '.join(z)}) VALUES ({', '.join('?' * len(z))})",
                      list(z.values())).lastrowid


def wiederherstellen(db, r):
    d, entity = r["daten"], r["entity"]

    def bezuege_pruefen(tab, zeile):  # Zuordnungen zu Einträgen, die es nicht mehr gibt, leer lassen
        for f in P.ALL_ENTITIES.get(tab, {}).get("all_fields", ()):
            if f["type"] == "ref" and zeile.get(f["name"]) and not db.execute(
                    f"SELECT 1 FROM {f['ref']} WHERE id=?", (zeile[f["name"]],)).fetchone():
                zeile[f["name"]] = None
        return zeile
    neu = {(entity, d["zeile"]["id"]): _einfuegen(db, entity, bezuege_pruefen(entity, dict(d["zeile"])))}
    rid = neu[(entity, d["zeile"]["id"])]
    for tab, spalte, zeile in d["kinder"]:
        neu[(tab, zeile["id"])] = _einfuegen(db, tab, bezuege_pruefen(tab, {**zeile, spalte: rid}))
    for tab in ("belege", "bilder"):
        for z in d[tab]:
            _einfuegen(db, tab, {**z, "entity_id": neu[(z["entity"], z["entity_id"])]})
    for tab, spalte, i, created in d["bezuege"]:
        db.execute(f"UPDATE {tab} SET {spalte}=? WHERE id=? AND {spalte} IS NULL AND created IS ?", (rid, i, created))
    db.execute("DELETE FROM papierkorb WHERE id=?", (r["id"],))
    db.commit()
    return rid


def _endgueltig(db, r):
    for b in json.loads(r["daten"])["bilder"] if isinstance(r["daten"], str) else r["daten"]["bilder"]:
        for pfad in P._bild_paths(b["datei"]):
            try:
                os.remove(pfad)
            except OSError:
                pass
    db.execute("DELETE FROM papierkorb WHERE id=?", (r["id"],))


def papierkorb_leeren():
    """Einträge entfernen, deren Frist abgelaufen ist."""
    grenze = (dt.datetime.now() - dt.timedelta(days=TAGE_PAPIERKORB)).isoformat(timespec="seconds")
    db = _db()
    try:
        alt = db.execute("SELECT * FROM papierkorb WHERE geloescht < ?", (grenze,)).fetchall()
        for r in alt:
            _endgueltig(db, r)
        db.commit()
        return len(alt)
    finally:
        db.close()


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = P.app
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    @app.route("/backup/automatik", methods=["POST"])
    @P.login_required("admin")
    def backup_automatik():
        db = P.get_db()
        if request.form.get("aktion") == "jetzt":
            name, fehler = backup_lauf()
            P.audit("Backup erstellt" if name else "Backup fehlgeschlagen", detail=name or fehler)
            flash(f"Backup erstellt und geprüft: {name}" if name else f"Backup hat nicht geklappt: {fehler}",
                  "ok" if name else "error")
            return redirect(url_for("backup"))
        uhr = request.form.get("uhrzeit", "").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", uhr):
            flash("Uhrzeit bitte als HH:MM angeben, z. B. 03:00.", "error")
            return redirect(url_for("backup"))
        behalten = P.to_int(request.form.get("behalten"), 14)
        _set(db, "backup_auto", "1" if request.form.get("auto") else "0")
        _set(db, "backup_uhrzeit", uhr)
        _set(db, "backup_behalten", str(behalten if behalten in BEHALTEN_OPTIONEN else 14))
        _set(db, "backup_versuch", "")
        db.commit()
        P.audit("Automatisches Backup eingestellt",
                detail=f"{'täglich ' + uhr if request.form.get('auto') else 'aus'}, {behalten} behalten")
        flash("Einstellungen gespeichert.", "ok")
        return redirect(url_for("backup"))

    @app.route("/backup/auto/<datei>")
    @P.login_required("admin")
    def backup_auto_datei(datei):
        if datei not in {b["datei"] for b in liste()}:
            abort(404)
        P.audit("Backup heruntergeladen", detail=datei)
        return send_file(os.path.abspath(os.path.join(ordner()[0], datei)), mimetype="application/zip",
                         as_attachment=True, download_name=datei)

    @app.route("/papierkorb")
    @P.login_required("editor")
    def papierkorb():
        return render_template("papierkorb.html", rows=sichtbar(), tage=TAGE_PAPIERKORB)

    @app.route("/papierkorb/<int:pid>/<aktion>", methods=["POST"])
    @P.login_required("editor")
    def papierkorb_aktion(pid, aktion):
        r = next((x for x in sichtbar() if x["id"] == pid), None)
        if not r or aktion not in ("wiederherstellen", "endgueltig"):
            abort(404)
        db = P.get_db()
        singular = P.ALL_ENTITIES[r["entity"]]["singular"]
        name = P.AUDIT_PRIVAT if r["sichtbarkeit"] == P.PRIVAT else r["titel"]
        if aktion == "wiederherstellen":
            rid = wiederherstellen(db, r)
            P.audit("Wiederhergestellt", r["entity"], rid, name)
            flash(f"{singular} „{r['titel']}“ ist wieder da.", "ok")
            return redirect(url_for("entity_detail", entity=r["entity"], rid=rid))
        _endgueltig(db, r)
        db.commit()
        P.audit("Endgültig gelöscht", r["entity"], None, name)
        flash(f"{singular} „{r['titel']}“ endgültig gelöscht.", "ok")
        return redirect(url_for("papierkorb"))
