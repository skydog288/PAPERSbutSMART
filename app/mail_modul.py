"""
E-Mail in PAPERSbutSMART: Erinnerungen an Fristen und „Passwort vergessen“

- Der Admin hinterlegt unter „📧 E-Mail-Versand“ einmal den Mailserver (SMTP).
- Jeder Benutzer trägt unter „Mein Konto“ seine Adresse ein und wählt, welche Fristen er
  gemeldet bekommen möchte (z. B. Kündigungsfristen der Verträge, Termine und Erinnerungen).
- Einmal täglich zur eingestellten Uhrzeit prüft das Portal alle Fristen. Jede Person bekommt
  höchstens eine Sammel-Mail. Jede Frist wird nur in drei Stufen gemeldet: beim Eintritt in den
  gewählten Vorlauf, 7 Tage vorher und am Fälligkeitstag – nicht jeden Tag erneut.
- „Passwort vergessen?“ auf der Anmeldeseite schickt einen Link, der 60 Minuten gültig ist und
  nur einmal funktioniert. Die Zwei-Faktor-Anmeldung bleibt davon unberührt.

Einbindung in app.py:
  - register(sys.modules[__name__])  → Routen und Tabellen (vor init_db())
  - start_planer()                   → täglicher Versand im Hintergrund (nach init_db())
"""
import datetime as dt
import hashlib
import html
import json
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

P = None  # Portal-Modul (app.py), wird in register() gesetzt

KATEGORIEN = [  # Schlüssel, Bezeichnung, benötigtes Modul
    ("vertraege", "Verträge: letzter Kündigungstag und Vertragsende", "vertraege"),
    ("termine", "Termine & Erinnerungen (Ausweise, Steuer, Wartungen …)", "vertraege"),
    ("konten", "Konten & Karten: Karte läuft ab", "konten"),
    ("einkommen", "Arbeit: Probezeit, Befristung und Ende eines Arbeitsvertrags", "einkommen"),
    ("versicherungen", "Versicherungen: bei offenen Schadenfällen nachfragen", "versicherungen"),
    ("immobilien", "Immobilien: offene Mieten, Mieterhöhung, Nebenkostenabrechnung, Zinsbindung, Energieausweis",
     "immobilien"),
    ("kfz", "Fahrzeuge: HU/AU, Inspektion, Reifenwechsel, Garantieende", "kfz"),
    ("rechnungen", "Rechnungen: Garantie endet, Rückgabefrist", "rechnungen"),
    ("altersvorsorge", "Altersvorsorge: Rente beantragen, Auszahlung, Wiedervorlage", "altersvorsorge"),
    ("notfall", "Notfallordner: einmal im Jahr prüfen und neu drucken", "notfall"),
]
KAT_LABEL = {k: t for k, t, _ in KATEGORIEN}
VORLAUF_OPTIONEN = [7, 14, 30, 45, 60, 90]
STUFEN = {1: "Demnächst fällig", 2: "In den nächsten 7 Tagen", 3: "Heute fällig oder überfällig"}
EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")
RESET_MINUTEN = 60

DEFAULTS = dict(mail_server="", mail_port="587", mail_sicherheit="starttls", mail_benutzer="", mail_passwort="",
                mail_absender="", mail_absender_name="", mail_tls_pruefen="1", portal_url="", mail_uhrzeit="07:00",
                mail_werktags="1", mail_reset="1", mail_letzter_lauf="", mail_status="",
                mail_fehler="", mail_versuch="")


# ---------------------------------------------------------------------------- Einstellungen
def _settings(db):
    werte = dict(DEFAULTS)
    for k, v in db.execute("SELECT key, value FROM portal_settings WHERE key LIKE 'mail_%' OR key='portal_url'"):
        werte[k] = v if v is not None else ""
    return werte


def _set(db, key, value):
    db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def konfiguriert(cfg):
    return bool(cfg["mail_server"] and cfg["mail_absender"])


def gueltige_adresse(a):
    return bool(a) and len(a) <= 200 and bool(EMAIL_RE.match(a))


# ---------------------------------------------------------------------------- Versand
def _smtp_verbinden(cfg):
    """Verbindung zum Mailserver. In den Tests wird diese Funktion durch eine Attrappe ersetzt."""
    port = int(cfg["mail_port"] or 587)
    ctx = ssl.create_default_context()
    if cfg["mail_tls_pruefen"] != "1":  # nur für interne Server mit eigenem Zertifikat
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if cfg["mail_sicherheit"] == "ssl":
        s = smtplib.SMTP_SSL(cfg["mail_server"], port, context=ctx, timeout=20)
    else:
        s = smtplib.SMTP(cfg["mail_server"], port, timeout=20)
        s.ehlo()
        if cfg["mail_sicherheit"] == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
    if cfg["mail_benutzer"]:
        s.login(cfg["mail_benutzer"], P.decrypt(cfg["mail_passwort"]) if cfg["mail_passwort"] else "")
    return s


def senden(cfg, an, betreff, text, html_text=None):
    msg = EmailMessage()
    msg["Subject"] = betreff
    msg["From"] = formataddr((cfg["mail_absender_name"] or P.BRAND_NAME, cfg["mail_absender"]))
    msg["To"] = an
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=cfg["mail_absender"].rsplit("@", 1)[-1])
    msg["Auto-Submitted"] = "auto-generated"  # verhindert Abwesenheitsnotizen als Antwort
    msg.set_content(text)
    if html_text:
        msg.add_alternative(html_text, subtype="html")
    s = _smtp_verbinden(cfg)
    try:
        s.send_message(msg)
    finally:
        try:
            s.quit()
        except Exception:
            pass


def _html_mail(titel, absaetze_html, fuss=""):
    """Schlichtes HTML-Gerüst, das in allen Mailprogrammen funktioniert."""
    return f"""<!DOCTYPE html><html lang="de"><body style="margin:0;padding:0;background:#f3f4f6">
<div style="max-width:640px;margin:0 auto;padding:24px;font-family:Arial,Helvetica,sans-serif;color:#1f2937">
<div style="background:#1F3A5F;color:#ffffff;padding:14px 20px;border-radius:8px 8px 0 0;font-size:15px;border-bottom:3px solid #F28C28">
<b>{html.escape(P.BRAND_NAME)}</b></div>
<div style="background:#ffffff;padding:20px;border-radius:0 0 8px 8px;border:1px solid #e5e7eb;border-top:0">
<h2 style="margin:0 0 14px 0;font-size:18px">{html.escape(titel)}</h2>
{absaetze_html}
</div>
<p style="font-size:11px;color:#6b7280;margin:12px 4px">{fuss}</p>
</div></body></html>"""


# ---------------------------------------------------------------------------- Fristen
def kategorie(x):
    if x.get("modul") in ("immobilien", "kfz", "rechnungen", "altersvorsorge", "notfall"):
        return x["modul"]
    return {"termine": "termine", "konten": "konten", "einkommen": "einkommen",
            "schaeden": "versicherungen"}.get(x.get("link_entity"), "vertraege")


def frist_schluessel(x):
    # Geschätzte Termine (Wartung nach km) verschieben sich täglich etwas – dann ohne Datum,
    # sonst käme jeden Tag eine neue Meldung. Bei echten Terminen gehört das Datum dazu,
    # damit nach einer Verlängerung (neue HU) wieder erinnert wird.
    teil = "" if x.get("hinweis") == "geschätzt" else (x["datum"].isoformat() if x.get("datum") else "")
    return f"{x['link_entity']}:{x['link_id']}:{x['titel']}:{teil}"[:300]


def stufe(tage, vorlauf):
    if tage is None:
        return 0
    if tage <= 0:
        return 3
    if tage <= min(7, vorlauf):
        return 2
    if tage <= vorlauf:
        return 1
    return 0


def prefs_von(row):
    try:
        p = json.loads(row["benachrichtigung"] or "{}")
    except (ValueError, TypeError):
        p = {}
    return dict(kategorien=[k for k in p.get("kategorien", []) if k in KAT_LABEL],
                vorlauf=p.get("vorlauf") if p.get("vorlauf") in VORLAUF_OPTIONEN else 30)


def erlaubte_kategorien(rechte, person_id=None):
    """Nur Kategorien anbieten, deren Modul aktiv ist und die der Benutzer sehen darf."""
    return [(k, titel) for k, titel, modul in KATEGORIEN
            if modul in P.ENABLED_MODULES and rechte["mods"].get(modul, 0) >= 1]


def fristen_fuer(row, prefs):
    """Fristen, die dieser Benutzer sehen darf und abonniert hat – inklusive seiner eigenen privaten Einträge.
    Läuft in einem eigenen Anfrage-Kontext, damit Rechte und Zwischenspeicher nicht mit anderen Benutzern
    vermischt werden."""
    from flask import g
    with P.app.test_request_context("/"):
        rechte = P._rights_from_row(row)
        g._rights, g._uid = rechte, row["id"]
        erlaubt = {k for k, _ in erlaubte_kategorien(rechte)}
        wahl = set(prefs["kategorien"]) & erlaubt
        if not wahl:
            return []
        ctx = P.filter_ctx(P.build_context())
        out = []
        for x in P.all_deadlines(ctx):
            k = kategorie(x)
            if k in wahl and x.get("datum"):
                out.append(dict(x, kategorie=k, schluessel=frist_schluessel(x)))
        return out


def anrede(row):
    """Vorname aus den Personendaten, sonst der Benutzername."""
    if row["person_id"]:
        db = sqlite3.connect(P.DB_PATH, timeout=15)
        try:
            p = db.execute("SELECT vorname FROM personen WHERE id=?", (row["person_id"],)).fetchone()
        finally:
            db.close()
        if p and p[0]:
            return p[0]
    return row["username"]


def _mail_inhalt(cfg, row, eintraege):
    basis = (cfg["portal_url"] or "").rstrip("/")
    eintraege.sort(key=lambda e: (-e["stufe"], e["datum"]))
    n_ueber = sum(1 for e in eintraege if e["stufe"] == 3)
    betreff = f"{P.BRAND_NAME}: {len(eintraege)} Frist{'en' if len(eintraege) != 1 else ''}"
    if n_ueber:
        betreff += f", davon {n_ueber} fällig/überfällig"
    text = [f"Hallo {anrede(row)},", "", "folgende Fristen stehen an:", ""]
    teile = []
    for st in (3, 2, 1):
        gruppe = [e for e in eintraege if e["stufe"] == st]
        if not gruppe:
            continue
        text.append(f"== {STUFEN[st]} ==")
        zeilen = []
        for e in gruppe:
            t = e["tage"]
            wann = ("heute" if t == 0 else "morgen" if t == 1 else "seit gestern überfällig" if t == -1
                    else f"seit {-t} Tagen überfällig" if t < 0 else f"in {t} Tagen")
            bezug = f"{e['bezug']}: " if e.get("bezug") else ""
            link = basis + (e.get("pfad") or f"/e/{e['link_entity']}/{e['link_id']}") if basis else ""
            text.append(f"- {P.fmt_date(e['datum'])} ({wann}) – {bezug}{e['titel']}" + (f"\n  {link}" if link else ""))
            farbe = "#b91c1c" if st == 3 else ("#b45309" if st == 2 else "#374151")
            titel_html = html.escape(f"{bezug}{e['titel']}")
            if link:
                titel_html = f'<a href="{html.escape(link)}" style="color:#1d4ed8">{titel_html}</a>'
            zeilen.append(
                f'<tr><td style="padding:6px 10px 6px 0;width:140px;white-space:nowrap;vertical-align:top;color:{farbe}">'
                f'<b>{P.fmt_date(e["datum"])}</b><br><span style="font-size:12px">{html.escape(wann)}</span></td>'
                f'<td style="padding:6px 0;vertical-align:top">{titel_html}<br>'
                f'<span style="font-size:12px;color:#6b7280">{html.escape(KAT_LABEL[e["kategorie"]])}</span></td></tr>')
        text.append("")
        teile.append(f'<h3 style="font-size:14px;margin:16px 0 6px 0;color:{farbe}">{STUFEN[st]}</h3>'
                     f'<table style="border-collapse:collapse;font-size:14px;width:100%">{"".join(zeilen)}</table>')
    fuss = ("Diese Mail wurde automatisch erstellt. Welche Fristen du bekommst, stellst du im Portal unter "
            "„Mein Konto → E-Mail-Benachrichtigungen“ ein.")
    text += ["", fuss + (f"\n{basis}/konto" if basis else "")]
    einleitung = f"<p>Hallo {html.escape(anrede(row))},<br>folgende Fristen stehen an:</p>"
    return betreff, "\n".join(text), _html_mail("Anstehende Fristen", einleitung + "".join(teile), html.escape(fuss))


def pruefen_fuer_benutzer(cfg, row, senden_ok=True):
    """Neue Meldungen für einen Benutzer ermitteln und als eine Mail verschicken. Gibt die Anzahl zurück."""
    prefs = prefs_von(row)
    if not gueltige_adresse(row["email"] or "") or not prefs["kategorien"]:
        return 0
    db = sqlite3.connect(P.DB_PATH, timeout=15)
    try:
        bisher = {k: s for k, s in db.execute("SELECT frist_key, stufe FROM mail_versand WHERE user_id=?",
                                              (row["id"],))}
        neu = []
        for x in fristen_fuer(row, prefs):
            st = stufe(x["tage"], prefs["vorlauf"])
            if st and st > bisher.get(x["schluessel"], 0):
                neu.append(dict(x, stufe=st))
        if not neu:
            return 0
        if senden_ok:
            senden(cfg, row["email"], *_mail_inhalt(cfg, row, neu))
        jetzt = dt.datetime.now().isoformat(timespec="seconds")
        db.executemany("INSERT INTO mail_versand (user_id, frist_key, stufe, gesendet) VALUES (?,?,?,?) "
                       "ON CONFLICT(user_id, frist_key) DO UPDATE SET stufe=excluded.stufe, gesendet=excluded.gesendet",
                       [(row["id"], e["schluessel"], e["stufe"], jetzt) for e in neu])
        db.commit()
        return len(neu)
    finally:
        db.close()


def lauf(ausloeser="Zeitplan"):
    """Alle Benutzer prüfen. Gibt (Mails, Fristen, Fehlerliste) zurück."""
    db = sqlite3.connect(P.DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    cfg = _settings(db)
    nutzer = db.execute("SELECT * FROM users WHERE COALESCE(email,'') <> '' "
                        "AND COALESCE(benachrichtigung,'') <> ''").fetchall()
    db.close()
    if not konfiguriert(cfg):
        return 0, 0, ["Mailversand ist nicht eingerichtet."]
    mails = fristen = 0
    fehler = []
    for row in nutzer:
        try:
            n = pruefen_fuer_benutzer(cfg, row)
            if n:
                mails += 1
                fristen += n
        except Exception as e:  # ein Fehler bei einem Benutzer stoppt nicht die anderen
            fehler.append(f"{row['username']}: {e}")
    status = (f"{dt.datetime.now():%d.%m.%Y %H:%M} ({ausloeser}): {mails} Mail(s) mit {fristen} Frist(en)"
              + (f" – Fehler: {'; '.join(fehler)}" if fehler else ""))
    db = sqlite3.connect(P.DB_PATH, timeout=15)
    _set(db, "mail_status", status[:2000])
    # Fehler merken: Hinweis auf der Startseite und neuer Versuch in einer Stunde. Was schon verschickt ist, kommt
    # dabei nicht doppelt.
    _set(db, "mail_fehler", "; ".join(fehler)[:300])
    _set(db, "mail_versuch", (dt.datetime.now() + dt.timedelta(hours=1)).isoformat(timespec="seconds")
         if fehler else "")
    # alte Einträge aufräumen (länger als ein Jahr her)
    db.execute("DELETE FROM mail_versand WHERE gesendet < ?",
               ((dt.date.today() - dt.timedelta(days=400)).isoformat(),))
    db.execute("DELETE FROM pw_reset WHERE ablauf < ?", (dt.datetime.now().isoformat(timespec="seconds"),))
    db.commit()
    db.close()
    return mails, fristen, fehler


def _faellig_pruefen():
    db = sqlite3.connect(P.DB_PATH, timeout=15)
    try:
        cfg = _settings(db)
        if not konfiguriert(cfg):
            return False
        jetzt = dt.datetime.now()
        if jetzt.strftime("%H:%M") < (cfg["mail_uhrzeit"] or "07:00"):
            return False
        if cfg["mail_werktags"] == "1" and jetzt.weekday() >= 5:
            return False
        if cfg["mail_versuch"] > jetzt.isoformat():
            return False
        heute = jetzt.date().isoformat()
        db.execute("INSERT OR IGNORE INTO portal_settings (key, value) VALUES ('mail_letzter_lauf', '')")
        # nur einmal pro Tag (nach einem Fehler erneut) – auch wenn mehrere Prozesse gleichzeitig prüfen
        if cfg["mail_versuch"]:
            db.execute("UPDATE portal_settings SET value='' WHERE key IN ('mail_letzter_lauf', 'mail_versuch')")
        if db.execute("UPDATE portal_settings SET value=? WHERE key='mail_letzter_lauf' AND value<>?",
                      (heute, heute)).rowcount != 1:
            db.commit()
            return False
        db.commit()
    finally:
        db.close()
    lauf()
    return True


def start_planer():
    def schleife():
        time.sleep(30)
        while True:
            try:
                _faellig_pruefen()
            except Exception as e:
                print(f"[Mail] Fehler beim täglichen Versand: {e}", flush=True)
            try:
                P.wartung.planer()
            except Exception as e:
                print(f"[Backup] Fehler: {e}", flush=True)
            time.sleep(60)
    threading.Thread(target=schleife, name="mail-planer", daemon=True).start()


# ---------------------------------------------------------------------------- Konto-Seite
def konto_kontext(row):
    """Zusätzliche Werte für die Seite „Mein Konto“."""
    db = P.get_db()
    cfg = _settings(db)
    rechte = P.user_rights()
    person_mail = ""
    if row["person_id"]:
        p = db.execute("SELECT email FROM personen WHERE id=?", (row["person_id"],)).fetchone()
        person_mail = (p[0] or "") if p else ""
    return dict(mail_aktiv=konfiguriert(cfg), mail_adresse=row["email"] or "", mail_vorschlag=person_mail,
                mail_kategorien=erlaubte_kategorien(rechte), mail_prefs=prefs_von(row),
                mail_vorlauf_optionen=VORLAUF_OPTIONEN)


# ---------------------------------------------------------------------------- Routen
def register(portal):
    global P
    P = portal
    app = P.app
    from flask import abort, flash, redirect, render_template, request, session, url_for

    db0 = sqlite3.connect(P.DB_PATH)
    db0.execute("""CREATE TABLE IF NOT EXISTS mail_versand (
        user_id INTEGER NOT NULL, frist_key TEXT NOT NULL, stufe INTEGER NOT NULL, gesendet TEXT,
        PRIMARY KEY (user_id, frist_key))""")
    db0.execute("""CREATE TABLE IF NOT EXISTS pw_reset (
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL, ablauf TEXT NOT NULL,
        created TEXT, ip TEXT)""")
    db0.commit()
    db0.close()
    P.SPERREN.update({"reset_ip": (5, 900), "reset_user": (3, 3600)})

    def reset_moeglich():
        cfg = _settings(P.get_db())
        return konfiguriert(cfg) and cfg["mail_reset"] == "1" and bool(cfg["portal_url"])

    app.jinja_env.globals.update(passwort_reset_aktiv=lambda: reset_moeglich())

    # ------------------------------------------------------------ Admin: Mailserver
    @app.route("/mail", methods=["GET", "POST"])
    @P.login_required("admin")
    def mail_settings():
        db = P.get_db()
        cfg = _settings(db)
        if request.method == "POST":
            f = request.form
            aktion = f.get("aktion", "speichern")
            if aktion == "speichern":
                port = P.to_int(f.get("mail_port"), 0)
                absender = f.get("mail_absender", "").strip()
                url = f.get("portal_url", "").strip().rstrip("/")
                uhr = f.get("mail_uhrzeit", "07:00").strip()
                if absender and not gueltige_adresse(absender):
                    flash("Die Absenderadresse ist ungültig.", "error")
                elif not 0 < port < 65536:
                    flash("Bitte einen gültigen Port angeben (meist 587 oder 465).", "error")
                elif url and not re.match(r"^https?://[^/\s]+(/[^\s]*)?$", url):
                    flash("Die Portal-Adresse muss mit https:// beginnen, z. B. https://haushalt.example.com", "error")
                elif not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", uhr):
                    flash("Uhrzeit bitte als HH:MM angeben, z. B. 07:00.", "error")
                else:
                    for k in ("mail_server", "mail_benutzer", "mail_absender_name"):
                        _set(db, k, f.get(k, "").strip())
                    _set(db, "mail_port", str(port))
                    _set(db, "mail_absender", absender)
                    _set(db, "portal_url", url)
                    _set(db, "mail_uhrzeit", uhr)
                    sicher = f.get("mail_sicherheit")
                    _set(db, "mail_sicherheit", sicher if sicher in ("starttls", "ssl", "keine") else "starttls")
                    for k in ("mail_tls_pruefen", "mail_werktags", "mail_reset"):
                        _set(db, k, "1" if f.get(k) else "0")
                    if f.get("mail_passwort"):
                        _set(db, "mail_passwort", P.encrypt(f["mail_passwort"]))
                    elif f.get("passwort_loeschen"):
                        _set(db, "mail_passwort", "")
                    db.commit()
                    P.audit("E-Mail-Versand eingerichtet", detail=f"{f.get('mail_server', '').strip()}:{port}")
                    flash("Einstellungen gespeichert.", "ok")
            elif aktion == "test":
                an = f.get("test_an", "").strip()
                if not konfiguriert(cfg):
                    flash("Bitte zuerst Server und Absender speichern.", "error")
                elif not gueltige_adresse(an):
                    flash("Bitte eine gültige Empfängeradresse für die Testmail angeben.", "error")
                else:
                    try:
                        senden(cfg, an, f"{P.BRAND_NAME}: Testmail",
                               "Der Mailversand aus dem Portal funktioniert.",
                               _html_mail("Testmail", "<p>Der Mailversand aus dem Portal funktioniert. 👍</p>"))
                        P.audit("Testmail gesendet", detail=an)
                        flash(f"Testmail an {an} verschickt.", "ok")
                    except Exception as e:
                        flash(f"Versand fehlgeschlagen: {e}", "error")
            elif aktion == "jetzt":
                # in eigenem Thread: jeder Benutzer wird mit seinen eigenen Rechten geprüft,
                # ohne die Anmeldung des Admins in dieser Anfrage zu berühren
                ergebnis = []
                t = threading.Thread(target=lambda: ergebnis.append(lauf("von Hand")))
                t.start()
                t.join(timeout=300)
                mails, fristen, fehler = ergebnis[0] if ergebnis else (0, 0, ["Zeitüberschreitung"])
                P.audit("Fristen-Mails von Hand ausgelöst", detail=f"{mails} Mails, {fristen} Fristen")
                if fehler:
                    flash("Fehler: " + "; ".join(fehler), "error")
                flash(f"Geprüft: {mails} Mail(s) mit {fristen} neuen Frist-Meldung(en) verschickt.", "ok")
            return redirect(url_for("mail_settings"))
        empfaenger = []
        for r in db.execute("SELECT * FROM users ORDER BY username"):
            p = prefs_von(r)
            letzte = db.execute("SELECT MAX(gesendet) FROM mail_versand WHERE user_id=?", (r["id"],)).fetchone()[0]
            empfaenger.append(dict(username=r["username"], email=r["email"] or "",
                                   kategorien=[KAT_LABEL[k] for k in p["kategorien"]], vorlauf=p["vorlauf"],
                                   letzte=letzte))
        return render_template("mail_einstellungen.html", cfg=cfg, passwort_gesetzt=bool(cfg["mail_passwort"]),
                               empfaenger=empfaenger, aktiv=konfiguriert(cfg),
                               vorschlag_url=request.url_root.rstrip("/"))

    # ------------------------------------------------------------ Benutzer: eigene Einstellungen
    @app.route("/konto/benachrichtigungen", methods=["POST"])
    @P.login_required()
    def mail_konto():
        db = P.get_db()
        row = db.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
        f = request.form
        if f.get("aktion") == "test":
            cfg = _settings(db)
            if not konfiguriert(cfg) or not gueltige_adresse(row["email"] or ""):
                flash("Testmail nicht möglich: Adresse speichern bzw. Mailversand vom Admin einrichten lassen.",
                      "error")
            else:
                try:
                    senden(cfg, row["email"], f"{P.BRAND_NAME}: Testmail",
                           "Diese Adresse ist für Benachrichtigungen aus dem Portal eingetragen.",
                           _html_mail("Testmail", "<p>Diese Adresse ist für Benachrichtigungen aus dem Portal "
                                                  "eingetragen. 👍</p>"))
                    flash(f"Testmail an {row['email']} verschickt.", "ok")
                except Exception as e:
                    flash(f"Versand fehlgeschlagen: {e}", "error")
            return redirect(url_for("account") + "#benachrichtigungen")
        adresse = f.get("email", "").strip()
        if adresse != (row["email"] or ""):
            # Adresse ändern nur mit Passwort: sonst könnte jemand an einem offenen PC seine eigene
            # Adresse eintragen und sich danach per „Passwort vergessen“ das Konto übernehmen.
            if not P.check_password_hash(row["password"], f.get("password", "")):
                flash("Zum Ändern der E-Mail-Adresse bitte dein aktuelles Passwort eingeben.", "error")
                return redirect(url_for("account") + "#benachrichtigungen")
            if adresse and not gueltige_adresse(adresse):
                flash("Die E-Mail-Adresse ist ungültig.", "error")
                return redirect(url_for("account") + "#benachrichtigungen")
            db.execute("UPDATE users SET email=? WHERE id=?", (adresse or None, row["id"]))
            P.audit("Eigene E-Mail-Adresse geändert", detail=adresse or "entfernt")
        erlaubt = {k for k, _ in erlaubte_kategorien(P.user_rights())}
        wahl = [k for k in f.getlist("kategorie") if k in erlaubt]
        vorlauf = P.to_int(f.get("vorlauf"), 30)
        db.execute("UPDATE users SET benachrichtigung=? WHERE id=?",
                   (json.dumps(dict(kategorien=wahl, vorlauf=vorlauf if vorlauf in VORLAUF_OPTIONEN else 30))
                    if wahl else None, row["id"]))
        db.commit()
        P.audit("Benachrichtigungen geändert", detail=", ".join(KAT_LABEL[k] for k in wahl) or "keine")
        flash("Benachrichtigungen gespeichert." + ("" if wahl else " Du bekommst keine Mails zu Fristen."), "ok")
        return redirect(url_for("account") + "#benachrichtigungen")

    # ------------------------------------------------------------ Passwort vergessen
    @app.route("/passwort-vergessen", methods=["GET", "POST"])
    def pw_vergessen():
        if not reset_moeglich():
            abort(404)
        if request.method == "POST":
            eingabe = request.form.get("name", "").strip()
            ip_key = [("reset_ip", P.client_ip())]
            if P._gesperrt(ip_key):
                flash("Zu viele Anfragen – bitte später erneut versuchen.", "error")
                return render_template("passwort_vergessen.html"), 429
            P._fehlversuch(ip_key)  # jede Anfrage zählt, damit niemand fremde Postfächer zuschütten kann
            db = P.get_db()
            treffer = db.execute("SELECT * FROM users WHERE username=? OR (lower(email)=lower(?) AND email<>'')",
                                 (eingabe, eingabe)).fetchall() if eingabe else []
            cfg = _settings(db)
            for row in treffer:
                user_key = [("reset_user", f"id:{row['id']}")]  # höchstens 3 Mails pro Stunde je Konto
                if P._gesperrt(user_key):
                    continue
                P._fehlversuch(user_key)
                if not gueltige_adresse(row["email"] or ""):
                    P.audit("Passwort-Reset ohne Mailadresse", detail=row["username"])
                    continue
                token = secrets.token_urlsafe(32)
                jetzt = dt.datetime.now()
                db.execute("DELETE FROM pw_reset WHERE user_id=?", (row["id"],))  # nur der neueste Link gilt
                db.execute("INSERT INTO pw_reset (user_id, token_hash, ablauf, created, ip) VALUES (?,?,?,?,?)",
                           (row["id"], hashlib.sha256(token.encode()).hexdigest(),
                            (jetzt + dt.timedelta(minutes=RESET_MINUTEN)).isoformat(timespec="seconds"),
                            jetzt.isoformat(timespec="seconds"), P.client_ip()))
                db.commit()
                link = f"{cfg['portal_url'].rstrip('/')}/passwort-neu/{token}"
                text = (f"Hallo {anrede(row)},\n\nfür dein Konto im Portal wurde ein neues Passwort angefordert.\n"
                        f"Über diesen Link legst du es fest (gültig {RESET_MINUTEN} Minuten, nur einmal nutzbar):\n\n"
                        f"{link}\n\nWarst du das nicht? Dann ignoriere diese Mail – dein Passwort bleibt "
                        f"unverändert.\nAnfrage von IP {P.client_ip()} am {jetzt:%d.%m.%Y um %H:%M} Uhr.")
                html_text = _html_mail("Neues Passwort festlegen", (
                    f"<p>Hallo {html.escape(anrede(row))},</p><p>für dein Konto im Portal wurde ein neues "
                    f"Passwort angefordert.</p><p style=\"margin:22px 0\"><a href=\"{html.escape(link)}\" "
                    f"style=\"background:#dc2626;color:#ffffff;padding:11px 18px;border-radius:6px;"
                    f"text-decoration:none;font-weight:bold\">Neues Passwort festlegen</a></p>"
                    f"<p style=\"font-size:13px;color:#6b7280\">Der Link ist {RESET_MINUTEN} Minuten gültig und "
                    f"funktioniert nur einmal.<br>Warst du das nicht? Dann ignoriere diese Mail – dein Passwort "
                    f"bleibt unverändert.</p>"),
                    html.escape(f"Anfrage von IP {P.client_ip()} am {jetzt:%d.%m.%Y um %H:%M} Uhr."))
                try:
                    senden(cfg, row["email"], f"{P.BRAND_NAME}: Neues Passwort festlegen", text, html_text)
                    P.audit("Passwort-Reset angefordert", detail=row["username"])
                except Exception as e:
                    P.audit("Passwort-Reset: Versand fehlgeschlagen", detail=f"{row['username']}: {e}")
            if not treffer:
                P.audit("Passwort-Reset für unbekannten Namen", detail=eingabe[:100])
            # Immer dieselbe Antwort: verrät nicht, ob es den Benutzer gibt
            flash("Falls ein Konto mit hinterlegter E-Mail-Adresse existiert, ist eine Mail mit einem Link "
                  "unterwegs. Bitte auch den Spam-Ordner prüfen.", "ok")
            return redirect(url_for("login"))
        return render_template("passwort_vergessen.html")

    def _token_zeile(token):
        if not token or len(token) > 100:
            return None
        r = P.get_db().execute("SELECT * FROM pw_reset WHERE token_hash=?",
                               (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not r or r["ablauf"] < dt.datetime.now().isoformat(timespec="seconds"):
            return None
        return r

    @app.route("/passwort-neu/<token>", methods=["GET", "POST"])
    def pw_neu(token):
        r = _token_zeile(token)
        if not r:
            flash("Dieser Link ist abgelaufen oder wurde schon benutzt. Bitte neu anfordern.", "error")
            return redirect(url_for("pw_vergessen") if reset_moeglich() else url_for("login"))
        db = P.get_db()
        user = db.execute("SELECT * FROM users WHERE id=?", (r["user_id"],)).fetchone()
        if not user:
            abort(404)
        if request.method == "POST":
            neu, neu2 = request.form.get("new", ""), request.form.get("new2", "")
            if len(neu) < 8 or neu != neu2:
                flash("Neues Passwort: mindestens 8 Zeichen und beide Eingaben gleich.", "error")
            else:
                # Link entwerten, bevor das Passwort gesetzt wird (nur einmal nutzbar)
                if db.execute("DELETE FROM pw_reset WHERE id=?", (r["id"],)).rowcount != 1:
                    abort(400)
                db.execute("UPDATE users SET password=? WHERE id=?", (P.generate_password_hash(neu), user["id"]))
                db.execute("DELETE FROM pw_reset WHERE user_id=?", (user["id"],))
                db.commit()
                for k in P._sperr_keys(user["username"]):
                    P.FAILED.pop(k, None)
                session.clear()
                P.audit("Passwort per Mail-Link zurückgesetzt", detail=user["username"])
                flash("Passwort geändert. Du kannst dich jetzt anmelden." +
                      (" Die Zwei-Faktor-Anmeldung bleibt aktiv." if user["totp_enabled"] else ""), "ok")
                return redirect(url_for("login"))
        return render_template("passwort_neu.html", username=user["username"])
