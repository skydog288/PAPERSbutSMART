"""
Rauchtest für PAPERSbutSMART – läuft bei jedem Pull Request automatisch (GitHub Actions).

Startet die App mit leerer Datenbank in einem Temp-Ordner, meldet sich an, ruft alle Seiten auf
und prüft Verträge, Fristen, „nur für mich“, Kalender-Abo, Termine, Mails und Sicherheit.
Aufruf lokal:  python tests/smoke_test.py
"""
import datetime as dt
import io
import json
import os
import re
import sqlite3
import sys
import tempfile

DATA = tempfile.mkdtemp(prefix="haushalt-test-")
os.environ.update(DATA_DIR=DATA, ADMIN_USER="admin", ADMIN_PASSWORD="admin12345", MAIL_PLANER="0",
                  BACKUP_DIR=os.path.join(DATA, "extern"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import app as portal  # noqa: E402
import mail_modul  # noqa: E402

FEHLER = []
HEUTE = dt.date.today()


def check(bedingung, text):
    print(("  ok    " if bedingung else "  FEHLER") + "  " + text)
    if not bedingung:
        FEHLER.append(text)


def login(user, pw):
    c = portal.app.test_client()
    t = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").get_data(as_text=True))
    c.post("/login", data={"username": user, "password": pw, "csrf": t.group(1) if t else ""})
    seite = c.get("/").get_data(as_text=True)
    m = re.search(r'name="csrf" content="([^"]+)"', seite)
    return c, (m.group(1) if m else "")


def db():
    d = sqlite3.connect(os.path.join(DATA, "haushalt.db"))
    d.row_factory = sqlite3.Row
    return d


print("Anmeldung und Grundseiten")
c, T = login("admin", "admin12345")
check(bool(T), "Admin-Login")
check(c.get("/health").status_code == 200, "/health")
for url in ["/", "/kalender", "/benutzer", "/protokoll", "/konto", "/suche?q=test", "/module", "/mail", "/backup"]:
    check(c.get(url).status_code == 200, f"GET {url}")
for e in portal.ENTITIES:
    check(c.get(f"/e/{e}").status_code == 200, f"Liste {e}")
    check(c.get(f"/e/{e}/neu").status_code == 200, f"Formular {e}")
check(c.post("/e/personen/neu", data={"vorname": "X"}).status_code == 400, "Formular ohne CSRF-Token abgewiesen")
check(len(db().execute("SELECT * FROM audit WHERE action='Login'").fetchall()) == 1, "Login steht im Protokoll")

print("Seitenleiste und Übersicht")
check("· PAPERSbutSMART</title>" in c.get("/").get_data(as_text=True), "Neuer Name PAPERSbutSMART im Seitentitel")
_s = c.get("/").get_data(as_text=True)
check('class="nav-mod"' in _s and "<summary>" in _s, "Seitenleiste: Module als aufklappbare Gruppen")
check('data-mod="verwaltung"' in _s and "Benutzer &amp; Rechte" in _s, "Seitenleiste: Admin-Seiten unter „Verwaltung“")
check(_s.count("<details") == _s.count("</details>"), "Übersicht: Aufklappbereiche korrekt geschlossen")
_s = c.get("/e/fahrzeuge").get_data(as_text=True) if "fahrzeuge" in portal.ENTITIES else ""
check(not _s or re.search(r'<details class="nav-mod" data-mod="kfz"\s+open', _s), "Seitenleiste: Gruppe der aktuellen Seite ist offen")
_s = c.get("/benutzer").get_data(as_text=True)
check(re.search(r'data-mod="verwaltung"\s+open', _s) is not None, "Seitenleiste: „Verwaltung“ offen auf Admin-Seiten")
_s = c.get("/e/personen").get_data(as_text=True)
check('class="mehr"' in _s and "Als CSV-Datei exportieren" in _s, "Liste: Export/Import im „⋯ Mehr“-Menü")
check(_s.count("<details") == _s.count("</details>"), "Liste: Aufklappbereiche korrekt geschlossen")


def post(client, token, url, daten):
    return client.post(url, data={**daten, "csrf": token})


print("Verträge und Fristen")
check(post(c, T, "/e/personen/neu", dict(vorname="Max", nachname="Mustermann", email="t@example.com")).status_code == 302,
      "Haushaltsmitglied anlegen")
# Versicherung: Beginn vor 20 Monaten, Laufzeit 12, Verlängerung 12, Frist 3 Monate → einmal verlängert
beginn = portal.add_months(HEUTE, -20)
r = post(c, T, "/e/vertraege/neu", dict(bezeichnung="Hausrat", kategorie="Versicherung", anbieter="HUK",
                                         vertragsnummer="H-4711", person_id="1", sichtbarkeit="gemeinsam",
                                         status="aktiv", beitrag="120,00", zahlweise="jährlich",
                                         beginn=beginn.isoformat(), laufzeit_monate="12", verlaengerung_monate="12",
                                         kuendigungsfrist_monate="3",
                                         bitwarden="https://vault.bitwarden.com/#/vault?itemId=abc"))
check(r.status_code == 302, "Vertrag anlegen")
v = dict(db().execute("SELECT * FROM vertraege WHERE id=1").fetchone())
c1 = portal.contract_dates(v)
ende_erwartet = portal.add_months(beginn, 24) - dt.timedelta(days=1)
check(c1["ende"] == ende_erwartet, f"Laufzeitende nach Verlängerung ({c1['ende']} = {ende_erwartet})")
check(c1["kuendigen_bis"] == portal.add_months(ende_erwartet, -3), "Letzter Kündigungstag = Ende − 3 Monate")
check(abs(portal.monatlich(v) - 10.0) < 0.001, "Jahresbeitrag 120 € = 10 € pro Monat")
check(v["owner_id"] == 1, "Ersteller wird gespeichert")
seite = c.get("/e/vertraege/1").get_data(as_text=True)
check("Vertrag löschen" in seite and 'class="mehr"' in seite, "Detailseite: Löschen im „⋯“-Menü")
check('id="belege"' in seite and seite.count("<details") == seite.count("</details>"), "Detailseite: Belege aufklappbar, Bereiche korrekt geschlossen")
check('data-label="' in c.get("/e/vertraege").get_data(as_text=True), "Liste: Spaltennamen für die Handy-Ansicht")
check("In Bitwarden öffnen" in seite and "vault.bitwarden.com" in seite, "Bitwarden-Link auf der Detailseite")
check("10,00 €" in seite, "Monatskosten auf der Detailseite")
r = post(c, T, "/e/vertraege/neu", dict(bezeichnung="Böse", kategorie="Sonstiges", status="aktiv",
                                         kundenportal="javascript:alert(1)"))
check(r.status_code == 200 and "https://" in r.get_data(as_text=True)
      and db().execute("SELECT COUNT(*) FROM vertraege").fetchone()[0] == 1, "Nur https-Links werden gespeichert")
# Befristeter Vertrag (endet von selbst), Monatsabo
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Netflix", kategorie="Streaming & Abos", status="aktiv",
                                     beitrag="13,99", zahlweise="monatlich", beginn=portal.add_months(HEUTE, -5).isoformat(),
                                     laufzeit_monate="1", verlaengerung_monate="1", kuendigungsfrist_monate="0"))
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Festgeld", kategorie="Sparen & Altersvorsorge", status="aktiv",
                                     ende_manuell=(HEUTE + dt.timedelta(days=30)).isoformat(), verlaengerung_monate="0"))
fr = portal.app.test_request_context("/")
with fr:
    from flask import session as s_
    s_["uid"] = 1
    portal.g._rights = portal._rights_from_row(db().execute("SELECT * FROM users WHERE id=1").fetchone())
    fristen = portal.all_deadlines(portal.build_context())
titel = [(x["bezug"], x["titel"]) for x in fristen]
check(any(b.startswith("Netflix") and t.startswith("Letzter Kündigungstag") for b, t in titel), "Monatsabo: Kündigungstag")
check(any(b.startswith("Festgeld") and t == "Vertrag endet" for b, t in titel), "Befristet: „Vertrag endet“")
seite = c.get("/").get_data(as_text=True)
check("23,99 €" in seite, "Übersicht: Fixkosten pro Monat (10,00 + 13,99)")
check("Festgeld" in seite, "Übersicht: Frist in den nächsten Tagen")
check(c.get("/e/vertraege?kategorie=Versicherung").get_data(as_text=True).count("data-href") == 1, "Filter Kategorie")
check("Hausrat" in c.get("/suche?q=H-4711").get_data(as_text=True), "Suche nach Vertragsnummer")

print("Restzahlung bis Laufzeitende")
_heute = HEUTE
_r = portal.restzahlung(dict(beitrag="10.00", zahlweise="monatlich", status="aktiv",
                             beginn=portal.add_months(_heute, -1).isoformat()),
                        dict(ende=portal.add_months(_heute, 11) - dt.timedelta(days=1)))
check(_r and _r["anzahl"] == 11 and abs(_r["summe"] - 110) < 0.01 and not _r["geschaetzt"],
      f"Monatlich: 11 offene Zahlungen = 110 € ({_r})")
_r = portal.restzahlung(dict(beitrag="120.00", zahlweise="jährlich", status="aktiv",
                             beginn=portal.add_months(_heute, -13).isoformat()),
                        dict(ende=portal.add_months(_heute, 11) - dt.timedelta(days=1)))
check(_r and _r["anzahl"] == 0, "Jährlich: Beitrag fürs laufende Jahr schon bezahlt → 0 offen")
_r = portal.restzahlung(dict(beitrag="50.00", zahlweise="monatlich", status="aktiv"),
                        dict(ende=portal.add_months(_heute, 3)))
check(_r and _r["geschaetzt"] and _r["anzahl"] in (3, 4), "Ohne Beginn: geschätzt („ca.“)")
check(portal.restzahlung(dict(beitrag="5", zahlweise="einmalig", status="aktiv"), dict(ende=_heute)) is None,
      "Einmalzahlung: keine Restsumme")
seite = c.get("/e/vertraege/1").get_data(as_text=True)
check("Noch zu zahlen bis" in seite, "Detailseite zeigt Restzahlung")

print("Termine und Erinnerungen")
post(c, T, "/e/termine/neu", dict(titel="Schornsteinfeger", datum=(HEUTE - dt.timedelta(days=3)).isoformat(),
                                   kategorie="Haus & Wohnung", wiederholung_monate="12", sichtbarkeit="gemeinsam",
                                   status="offen"))
post(c, T, "/e/termine/neu", dict(titel="Ausweis abholen", datum=HEUTE.isoformat(), kategorie="Ausweis & Dokumente",
                                   sichtbarkeit="gemeinsam", status="offen", vertrag_id="1"))
check(post(c, T, "/e/termine/1/erledigt", {}).status_code == 302, "Wiederkehrender Termin erledigt")
t1 = db().execute("SELECT datum, status FROM termine WHERE id=1").fetchone()
check(t1["datum"] == portal.add_months(HEUTE - dt.timedelta(days=3), 12).isoformat() and t1["status"] == "offen",
      "… rückt um 12 Monate weiter")
post(c, T, "/e/termine/2/erledigt", {})
check(db().execute("SELECT status FROM termine WHERE id=2").fetchone()[0] == "erledigt", "Einmaliger Termin erledigt")
check("Ausweis abholen" in c.get("/e/vertraege/1").get_data(as_text=True), "Termin erscheint beim Vertrag")

print("Zweiter Benutzer und „nur für mich“")
r = post(c, T, "/benutzer", dict(username="partnerin", password="partner12345", r_core="bearbeiten",
                                 r_vertraege="bearbeiten"))
check(r.status_code == 302, "Benutzer Partnerin anlegen")
p, PT = login("partnerin", "partner12345")
check(bool(PT), "Login Partnerin")
post(p, PT, "/e/vertraege/neu", dict(bezeichnung="Geheimes Depot", kategorie="Sparen & Altersvorsorge",
                                      sichtbarkeit=portal.PRIVAT, status="aktiv", beitrag="50", zahlweise="monatlich",
                                      beginn=HEUTE.isoformat()))
post(p, PT, "/e/termine/neu", dict(titel="Geschenk kaufen", datum=(HEUTE + dt.timedelta(days=5)).isoformat(),
                                    sichtbarkeit=portal.PRIVAT, status="offen"))
vid = db().execute("SELECT id FROM vertraege WHERE bezeichnung='Geheimes Depot'").fetchone()[0]
tid = db().execute("SELECT id FROM termine WHERE titel='Geschenk kaufen'").fetchone()[0]
check("Geheimes Depot" in p.get("/e/vertraege").get_data(as_text=True), "Partnerin sieht eigenen privaten Vertrag")
check("Hausrat" in p.get("/e/vertraege").get_data(as_text=True), "Partnerin sieht gemeinsame Verträge")
check("Geheimes Depot" not in c.get("/e/vertraege").get_data(as_text=True), "Admin sieht privaten Vertrag NICHT (Liste)")
check(c.get(f"/e/vertraege/{vid}").status_code == 404, "… nicht per Direktlink")
check(c.get(f"/e/vertraege/{vid}/bearbeiten").status_code == 403, "… nicht im Formular")
check(post(c, T, f"/e/vertraege/{vid}/loeschen", {}).status_code == 403, "… nicht löschbar")
check("Geheimes Depot" not in c.get("/suche?q=Depot").get_data(as_text=True), "… nicht in der Suche")
check("Geheimes Depot" not in c.get("/").get_data(as_text=True)
      and "23,99 €" in c.get("/").get_data(as_text=True), "… nicht in Übersicht und Kosten")
check("Geschenk kaufen" not in c.get("/kalender").get_data(as_text=True), "… privater Termin nicht im Kalender")
check("Geheimes Depot" not in c.get("/export/vertraege.csv").get_data(as_text=True), "… nicht im CSV-Export")
# Umstellen auf „nur für mich“: wer umstellt, wird Besitzer (Eintrag darf nicht verschwinden)
post(c, T, "/e/termine/neu", dict(titel="Umstelltermin", datum=(HEUTE + dt.timedelta(days=200)).isoformat(),
                                  sichtbarkeit="gemeinsam", status="offen"))
uid_ = db().execute("SELECT id FROM termine WHERE titel='Umstelltermin'").fetchone()[0]
post(p, PT, f"/e/termine/{uid_}/bearbeiten", dict(titel="Umstelltermin", datum=(HEUTE + dt.timedelta(days=200)).isoformat(),
                                                  sichtbarkeit=portal.PRIVAT, status="offen"))
partner_id = db().execute("SELECT id FROM users WHERE username='partnerin'").fetchone()[0]
check(db().execute("SELECT owner_id FROM termine WHERE id=?", (uid_,)).fetchone()[0] == partner_id
      and p.get(f"/e/termine/{uid_}").status_code == 200 and c.get(f"/e/termine/{uid_}").status_code == 404,
      "Auf „nur für mich“ umgestellt: gehört jetzt der Person, die umgestellt hat")
d_ = db()
d_.execute("INSERT INTO termine (titel, datum, status, sichtbarkeit, owner_id) VALUES ('Verwaister Termin', ?, 'offen', ?, "
           "NULL)", ((HEUTE + dt.timedelta(days=200)).isoformat(), portal.PRIVAT))
d_.commit()
seite = c.get("/benutzer").get_data(as_text=True)
check("sieht <strong>niemand</strong>" in seite and "partnerin</strong>: 3" in seite,
      "Benutzerseite: Anzahl privater Einträge und Einträge ohne Besitzer")
post(c, T, "/benutzer/private-ohne-besitzer", {})
check("Verwaister Termin" in c.get("/e/termine").get_data(as_text=True)
      and db().execute("SELECT sichtbarkeit FROM termine WHERE id=?", (uid_,)).fetchone()[0] == portal.PRIVAT,
      "Private Einträge ohne Besitzer wieder sichtbar, andere bleiben privat")
d_.execute("DELETE FROM termine WHERE titel IN ('Verwaister Termin', 'Umstelltermin')")
d_.commit()
check(post(c, T, "/e/termine/neu", dict(titel="Trick", datum=HEUTE.isoformat(), vertrag_id=str(vid),
                                        sichtbarkeit="gemeinsam", status="offen")).status_code == 200,
      "… nicht als Verknüpfung auswählbar")
check("73,99 €" in p.get("/").get_data(as_text=True), "Partnerin: Kosten inkl. eigenem privaten Vertrag")
check(p.get("/benutzer").status_code == 403 and p.get("/backup").status_code == 403, "Partnerin ohne Admin-Seiten")

print("Kalender-Abo (persönlich)")
ics_admin = c.get("/kalender").get_data(as_text=True)
m = re.search(r'(/kalender/1\.ics\?token=[0-9a-f]+)', ics_admin)
check(bool(m), "Abo-Link auf der Kalenderseite")
ics = portal.app.test_client().get(m.group(1)).get_data(as_text=True) if m else ""
check("BEGIN:VCALENDAR" in ics and "Hausrat" in ics and "Geschenk" not in ics, "Admin-Abo ohne Privates der Partnerin")
pm = re.search(r'(/kalender/\d+\.ics\?token=[0-9a-f]+)', p.get("/kalender").get_data(as_text=True))
ics_p = portal.app.test_client().get(pm.group(1)).get_data(as_text=True) if pm else ""
check("Geschenk kaufen" in ics_p and "Hausrat" in ics_p, "Partnerin-Abo mit eigenem privaten Termin")
check(portal.app.test_client().get("/kalender/1.ics?token=falsch").status_code == 403, "Falscher Abo-Schlüssel abgewiesen")
check(portal.app.test_client().get(m.group(1).replace("/1.ics", "/2.ics")).status_code == 403 if m else False,
      "Abo-Schlüssel gilt nur für den eigenen Benutzer")

print("E-Mail-Erinnerungen")
POSTAUSGANG = []


class FakeSMTP:
    def send_message(self, msg):
        POSTAUSGANG.append(msg)

    def quit(self):
        pass


mail_modul._smtp_verbinden = lambda cfg: FakeSMTP()


def mailtext(msg):
    return msg.get_body(preferencelist=("plain",)).get_content()


post(c, T, "/mail", {"aktion": "speichern", "mail_server": "smtp.test", "mail_port": "587",
                     "mail_sicherheit": "starttls", "mail_benutzer": "portal@example.com", "mail_passwort": "geheim123",
                     "mail_absender": "portal@example.com", "portal_url": "https://haushalt.test", "mail_uhrzeit": "07:00",
                     "mail_reset": "1", "mail_tls_pruefen": "1"})
cfg = mail_modul._settings(db())
check(cfg["mail_server"] == "smtp.test" and "geheim123" not in cfg["mail_passwort"], "Mailserver gespeichert, Passwort verschlüsselt")
post(c, T, "/konto/benachrichtigungen", {"email": "admin@example.com", "password": "admin12345",
                                         "kategorie": ["vertraege", "termine"], "vorlauf": "60"})
post(p, PT, "/konto/benachrichtigungen", {"email": "partnerin@example.com", "password": "partner12345",
                                          "kategorie": ["termine"], "vorlauf": "30"})
mails, anzahl, fehler = mail_modul.lauf("Test")
check(mails == 2 and not fehler, f"Täglicher Lauf: 2 Mails ({mails}, {fehler})")
an = {m_["To"]: mailtext(m_) for m_ in POSTAUSGANG}
check("Festgeld" in an.get("admin@example.com", "") and "Geschenk" not in an.get("admin@example.com", ""),
      "Admin-Mail: eigene Fristen, nichts Privates der Partnerin")
check("Geschenk kaufen" in an.get("partnerin@example.com", "") and "Festgeld" not in an.get("partnerin@example.com", ""),
      "Partnerin-Mail: nur gewählte Kategorie, inkl. eigenem privaten Termin")
POSTAUSGANG.clear()
mails, _, _ = mail_modul.lauf("Test")
check(mails == 0, "Keine doppelte Mail am selben Tag")

print("Konten & Karten")
check(post(c, T, "/e/konten/neu", dict(bezeichnung="Gemeinschaftskonto", kontoart="Gemeinschaftskonto",
                                       bank="Sparkasse", person_id="1", iban="DE89370400440532013000",
                                       iban_ende="3000", sichtbarkeit="gemeinsam", status="aktiv",
                                       karte_gueltig_bis=(HEUTE + dt.timedelta(days=20)).isoformat(),
                                       gebuehr="4,95", gebuehr_zahlweise="monatlich")).status_code == 302,
      "Konto anlegen")
kid = db().execute("SELECT id, iban FROM konten WHERE bezeichnung='Gemeinschaftskonto'").fetchone()
check(kid["iban"] and "DE89" not in kid["iban"], "IBAN verschlüsselt gespeichert")
check(post(c, T, "/e/vertraege/1/bearbeiten", {**dict(db().execute("SELECT * FROM vertraege WHERE id=1").fetchone()),
                                               "beitrag": "120,00", "konto_id": str(kid["id"])}).status_code == 302,
      "Vertrag dem Konto zuordnen")
form = c.get("/e/vertraege/neu").get_data(as_text=True)
check('name="konto_id"' in form and "Gemeinschaftskonto · Sparkasse" in form, "Auswahlfeld „Abbuchung von“ im Vertrag")
seite = c.get(f"/e/konten/{kid['id']}").get_data(as_text=True)
check("10,00 €" in seite and "Hausrat" in seite, "Konto zeigt Abbuchungen und Verträge")
check("4,95 €" in seite, "Konto zeigt Kontoführungsgebühr")
check("Karte läuft ab" in c.get("/kalender").get_data(as_text=True), "Kartenablauf im Fristenkalender")
check("Gemeinschaftskonto" in c.get("/e/personen").get_data(as_text=True), "Konto beim Haushaltsmitglied")
check("Abbuchungen je Konto" in c.get("/").get_data(as_text=True), "Übersicht: Abbuchungen je Konto")
r = c.post(f"/e/konten/{kid['id']}/geheim/iban", data={"csrf": T})
check(r.status_code == 200 and r.get_json()["value"] == "DE89370400440532013000", "IBAN anzeigen (protokolliert)")
# Übernahme alter Freitext-Angaben „Abbuchung von“
d_ = db()
d_.execute("ALTER TABLE vertraege ADD COLUMN konto TEXT")  # so wie in Datenbanken aus Version 1.0
d_.execute("INSERT INTO vertraege (bezeichnung, status, konto, owner_id, sichtbarkeit) "
           "VALUES ('Altvertrag', 'aktiv', 'Girokonto Alt', 1, 'gemeinsam')")
d_.commit()
d_.execute("UPDATE users SET rechte=? WHERE username='partnerin'",
           (json.dumps({"core": "bearbeiten", "vertraege": "bearbeiten"}),))  # Rechte wie in Version 1.0
d_.commit()
portal.init_db()
_r = json.loads(db().execute("SELECT rechte FROM users WHERE username='partnerin'").fetchone()[0])
check(all(_r.get(m) == "bearbeiten" for m in ("konten", "einkommen", "versicherungen", "notfall", "kfz", "rechnungen",
                                              "altersvorsorge", "haushaltsbuch")),
      "Update: Partnerin bekommt Rechte für neue Module wie für Verträge")
alt = db().execute("SELECT v.konto, k.bezeichnung FROM vertraege v JOIN konten k ON k.id=v.konto_id "
                   "WHERE v.bezeichnung='Altvertrag'").fetchone()
check(alt is not None and alt["bezeichnung"] == "Girokonto Alt" and not alt["konto"],
      "Alte Freitext-Konten werden automatisch als Konto angelegt und zugeordnet")

print("Arbeit & Einkommen")
check(post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Muster GmbH", art="Vollzeit", person_id="1",
                                          position="Sachbearbeiter", sichtbarkeit="gemeinsam", status="aktiv",
                                          beginn="2020-01-01", netto_monat="3000", brutto_monat="5000",
                                          gehaelter_jahr="13", sonder_netto_jahr="600",
                                          konto_id=str(kid["id"]))).status_code == 302, "Arbeitsvertrag 1 anlegen")
check(post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Nebenjob KG", art="Minijob", person_id="1",
                                          sichtbarkeit="gemeinsam", status="aktiv", beginn="2024-01-01",
                                          netto_monat="538", gehaelter_jahr="12",
                                          probezeit_bis=(HEUTE + dt.timedelta(days=10)).isoformat())).status_code == 302,
      "Zweiter Vertrag für dieselbe Person")
check(post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Alter Job AG", art="Vollzeit", person_id="1", status="beendet",
                                          sichtbarkeit="gemeinsam", netto_monat="2000")).status_code == 302,
      "Beendeter Vertrag")
e1 = dict(db().execute("SELECT * FROM einkommen WHERE arbeitgeber='Muster GmbH'").fetchone())
check(abs(portal.einkommen_monat(e1) - 3300.0) < 0.01, "Ø netto: 3000 × 13 + 600 = 3.300 € pro Monat")
seite = c.get("/").get_data(as_text=True)
check("Einnahmen und Ausgaben" in seite and "3.838,00 €" in seite, "Übersicht: Einnahmen 3.300 + 538 (beendeter zählt nicht)")
check("Bleibt übrig" in seite and "<progress" in seite, "Übersicht: Überschuss und Balken")
check("Probezeit endet" in c.get("/kalender").get_data(as_text=True), "Probezeit im Fristenkalender")
check("Gehaltseingang pro Monat" in c.get(f"/e/konten/{kid['id']}").get_data(as_text=True), "Gehaltseingang beim Konto")
pseite = c.get("/e/personen").get_data(as_text=True)
check("3.838,00 €" in pseite, "Einnahmen je Haushaltsmitglied")
check("Muster GmbH" in c.get("/e/personen/1").get_data(as_text=True) and
      "Nebenjob KG" in c.get("/e/personen/1").get_data(as_text=True), "Person zeigt alle Arbeitsverträge")
check(post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Ohne Person", status="aktiv")).status_code == 200,
      "Person ist Pflicht")

print("Versicherungen")
v1 = dict(db().execute("SELECT * FROM vertraege WHERE id=1").fetchone())
v1 = {k: ("" if x is None else x) for k, x in v1.items()}
check(post(c, T, "/e/vertraege/1/bearbeiten", {**v1, "beitrag": "120,00", "sparte": "Hausrat", "selbstbeteiligung": "150",
                                               "schadenhotline": "0123 456789", "versicherte": "Wohnung"}).status_code == 302,
      "Versicherung: Sparte und Selbstbeteiligung speichern")
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Haftpflicht A", kategorie="Versicherung", sparte="Privathaftpflicht",
                                     status="aktiv", beitrag="60", zahlweise="jährlich", sichtbarkeit="gemeinsam"))
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Haftpflicht B", kategorie="Versicherung", sparte="Privathaftpflicht",
                                     status="aktiv", beitrag="55", zahlweise="jährlich", sichtbarkeit="gemeinsam"))
seite = c.get("/versicherungen").get_data(as_text=True)
check(seite.count("Hausrat") >= 2 and "235,00 €" in seite, "Übersicht: alle Versicherungen und Summe pro Jahr (120+60+55)")
check("doppelt?" in seite, "Lückencheck: zwei Privathaftpflicht = doppelt?")
check("Berufsunfähigkeit" in seite and "Fehlt für: Max Mustermann" in seite, "Lückencheck: BU fehlt für berufstätige Person")
form = c.get("/e/schaeden/neu").get_data(as_text=True)
check("Haftpflicht A" in form and "Netflix" not in form, "Schadenfall: Auswahl zeigt nur Versicherungen")
r = post(c, T, "/e/schaeden/neu", dict(titel="Wasserschaden Küche", vertrag_id="1", datum=HEUTE.isoformat(),
                                       status="gemeldet", schadennummer="S-99",
                                       wiedervorlage=(HEUTE + dt.timedelta(days=14)).isoformat(),
                                       forderung="1.200,00", sichtbarkeit="gemeinsam"))
check(r.status_code == 302, "Schadenfall anlegen")
sid = db().execute("SELECT id FROM schaeden").fetchone()[0]
check("Fotos" in c.get(f"/e/schaeden/{sid}").get_data(as_text=True), "Schadenfall hat Fotobereich")
from PIL import Image  # noqa: E402
_buf = io.BytesIO(); Image.new("RGB", (40, 30), "red").save(_buf, "JPEG"); _buf.seek(0)
r = c.post(f"/e/schaeden/{sid}/bilder", data={"csrf": T, "kategorie": "Schaden", "fotos": (_buf, "s.jpg")},
           content_type="multipart/form-data")
check(db().execute("SELECT COUNT(*) FROM bilder WHERE entity='schaeden'").fetchone()[0] == 1, "Foto zum Schaden hochladen")
check("Schaden nachfassen" in c.get("/kalender").get_data(as_text=True), "Wiedervorlage im Fristenkalender")
check("Wasserschaden Küche" in c.get("/e/vertraege/1").get_data(as_text=True), "Schadenfall erscheint bei der Versicherung")

print("Notfallordner")
check(post(c, T, "/e/notfallinfos/neu", dict(titel="Testament", kategorie="Vorsorge & Vollmachten",
                                             ort="Ordner Vorsorge, Arbeitszimmer", hinweis="Notariat anrufen",
                                             telefon="0123 456789", sichtbarkeit="gemeinsam")).status_code == 302,
      "Notfall-Info anlegen")
seite = c.get("/notfallordner").get_data(as_text=True)
check(all(t in seite for t in ("Testament", "Ordner Vorsorge", "Gemeinschaftskonto", "Hausrat", "Muster GmbH",
                               "… 3000", "Netflix", "js-print")), "Notfallordner: Infos, Konten, Versicherungen, Arbeit, Verträge")
check("DE89370400440532013000" not in seite, "IBAN standardmäßig gekürzt")
check("DE89370400440532013000" in c.get("/notfallordner?iban=1").get_data(as_text=True), "Vollständige IBAN auf Wunsch")
check(db().execute("SELECT COUNT(*) FROM audit WHERE action='Notfallordner mit IBAN angezeigt'").fetchone()[0] == 1,
      "… und im Protokoll")
check("235,00" not in c.get("/notfallordner?ohnekosten=1").get_data(as_text=True)
      and "120,00 €" not in c.get("/notfallordner?ohnekosten=1").get_data(as_text=True), "Beiträge ausblendbar")
check("Geheimes Depot" not in seite, "Notfallordner ohne Privates anderer")

print("CSV-Import")
csv_text = "Bezeichnung;Kategorie;Anbieter;Beitrag (€);Zahlweise;Vertragsbeginn;Sichtbar für\n" \
           "Kfz-Steuer;KFZ;Finanzamt;180,00;jährlich;01.03.2025;\nHandy;Mobilfunk;O2;9,99;monatlich;2026-01-15;quatsch\n"
r = c.post("/import/vertraege", data={"csrf": T, "datei": (io.BytesIO(csv_text.encode("utf-8")), "v.csv")},
           content_type="multipart/form-data")
imp = db().execute("SELECT bezeichnung, beitrag, sichtbarkeit, owner_id FROM vertraege WHERE bezeichnung IN "
                   "('Kfz-Steuer','Handy') ORDER BY bezeichnung").fetchall()
check(len(imp) == 2 and imp[0]["beitrag"] == "9.99" and all(x["sichtbarkeit"] == "gemeinsam" and x["owner_id"] == 1
                                                             for x in imp), "Import: Beträge, Sichtbarkeit, Ersteller")

print("Paperless-Suche sortieren")
_docs = [dict(id=1, title="Rechnung alt", created_date="2023-01-05", correspondent=None),
         dict(id=2, title="Rechnung neu", created_date="2026-11-30", correspondent=None),
         dict(id=3, title="Rechnung mittel", created_date="2025-06-01", correspondent=None)]
_gesehen = []


def _fake_request(pfad, params=None, **kw):
    _gesehen.append(dict(params or {}))
    return {"results": list(_docs)}


_orig = (portal.paperless_request, portal.paperless_correspondents, portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN)
portal.paperless_request, portal.paperless_correspondents = _fake_request, lambda: {}
portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN = "http://paperless.test", "x"
portal.app.jinja_env.globals["PAPERLESS_API"] = True
check([d["id"] for d in portal.paperless_search("Rechnung")] == [2, 3, 1], "Standard: neueste zuerst")
check(_gesehen[-1].get("ordering") == "-created", "… Paperless wird nach Datum absteigend gefragt")
check([d["id"] for d in portal.paperless_search("Rechnung", "alt")] == [1, 3, 2], "Älteste zuerst")
check(_gesehen[-1].get("ordering") == "created", "… Paperless wird nach Datum aufsteigend gefragt")
portal.paperless_search("Rechnung", "treffer")
check("ordering" not in _gesehen[-1], "Beste Treffer: Reihenfolge von Paperless")
seite = c.get("/e/vertraege/1?pl_q=Rechnung&pl_sort=alt").get_data(as_text=True)
check(seite.find("Rechnung alt") < seite.find("Rechnung neu") and 'value="alt" selected' in seite,
      "Detailseite: Sortierung „Älteste zuerst“ ausgewählt und angewendet")
portal.paperless_request, portal.paperless_correspondents, portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN = _orig
portal.app.jinja_env.globals["PAPERLESS_API"] = False

print("Immobilien")
import immobilien  # noqa: E402
VJ = HEUTE.year - 1  # Vorjahr
check(post(c, T, "/e/immobilien/neu", dict(bezeichnung="Unser Haus", rolle="selbst gemietet", objektart="Einfamilienhaus",
                                           sichtbarkeit="gemeinsam", status="aktiv", haupthahn="Keller, links neben der Treppe",
                                           kontakt="Erika Mustermann", kontakt_telefon="0123 456789")).status_code == 302,
      "Objekt „selbst gemietet“ anlegen")
check(post(c, T, "/e/immobilien/neu", dict(bezeichnung="Haus Musterweg", rolle="vermietet", objektart="Einfamilienhaus",
                                           person_id="1", wohnflaeche="120", kaufdatum="2018-07-15", kaufpreis="300.000",
                                           kaufnebenkosten="30.000", gebaeudeanteil="80", afa_satz="2",
                                           energieausweis_bis=(HEUTE + dt.timedelta(days=30)).isoformat(),
                                           sichtbarkeit="gemeinsam", status="aktiv")).status_code == 302,
      "Objekt „vermietet“ anlegen")
o_m = db().execute("SELECT id FROM immobilien WHERE bezeichnung='Unser Haus'").fetchone()[0]
o_v = db().execute("SELECT id FROM immobilien WHERE bezeichnung='Haus Musterweg'").fetchone()[0]
check(post(c, T, "/e/mietverhaeltnisse/neu", dict(immobilie_id=str(o_m), partei="Erika Mustermann", kaltmiete="1.200",
                                                  nk_vz="200", hk_vz="100", beginn="2020-01-01", status="aktiv",
                                                  sichtbarkeit="gemeinsam")).status_code == 302, "Mietvertrag als Mieter")
check(post(c, T, "/e/mietverhaeltnisse/neu", dict(immobilie_id=str(o_v), partei="Max Muster", kaltmiete="1.000",
                                                  nk_vz="150", hk_vz="100", beginn="2019-01-01", faellig_tag="3",
                                                  personen="2", status="aktiv", sichtbarkeit="gemeinsam")).status_code == 302,
      "Mietvertrag als Vermieter")
mv_v = db().execute("SELECT id FROM mietverhaeltnisse WHERE partei='Max Muster'").fetchone()[0]
for kat, betrag, extra_ in (("Grundsteuer", "400", {}), ("Wasser & Abwasser", "600", {}),
                            ("Gartenpflege", "300", {"haushaltsnah": "300"}), ("Reparatur & Instandhaltung", "1000", {}),
                            ("Schuldzinsen", "5000", {})):
    check(post(c, T, "/e/immo_kosten/neu", dict(immobilie_id=str(o_v), datum=f"{VJ}-03-15", kategorie=kat, betrag=betrag,
                                                umlagefaehig="automatisch", schluessel="Wohnfläche",
                                                sichtbarkeit="gemeinsam", **extra_)).status_code == 302, f"Kosten {kat}")
check(post(c, T, "/e/darlehen/neu", dict(immobilie_id=str(o_v), bank="Musterbank", darlehensnummer="D-1", status="läuft",
                                         zinssatz="3", rate="1.200", restschuld="200.000", restschuld_stand=f"{VJ}-12-31",
                                         zinsbindung_bis=(HEUTE + dt.timedelta(days=300)).isoformat(),
                                         sichtbarkeit="gemeinsam")).status_code == 302, "Darlehen anlegen")
info = immobilien.darlehen_info(dict(zinssatz="3", rate="1200", restschuld="200000", restschuld_stand=f"{VJ}-12-31",
                                     status="läuft"), HEUTE.year)
# 200.000 € zu 3 %: erste Rate 500 € Zinsen + 700 € Tilgung, im Jahr knapp 5.900 € Zinsen
check(info and info["rest_heute"] < 200000 and 5800 < info["zinsen_jahr"] < 5950 and info["vollstaendig"],
      f"Darlehen: Restschuld sinkt, Zinsen im Jahr ca. 5.900 € ({info and round(info['zinsen_jahr'])})")

seite = c.get("/immobilien").get_data(as_text=True)
check("1.250,00 €" in seite and "1.500,00 €" in seite and "1.200,00 €" in seite,
      "Übersicht: Mieteinnahmen 1.250, eigene Miete 1.500, Darlehen 1.200 pro Monat")
seite = c.get("/").get_data(as_text=True)
check("5.088,00 €" in seite and "Immobilien darin enthalten" in seite, "Startseite: Mieteinnahmen zählen zu den Einnahmen")
seite = c.get(f"/e/immobilien/{o_v}").get_data(as_text=True)
check("Jahresübersicht für die Steuer" in seite and "Nebenkostenabrechnung Max Muster" in seite and "+ Darlehen" in seite,
      "Objektseite mit Aktionen")
check("Max Muster" in seite and "Musterbank" in seite and "Grundsteuer" in seite, "Objektseite zeigt Mietvertrag, Darlehen, Kosten")
check("Restschuld heute" in c.get("/e/darlehen/1").get_data(as_text=True), "Darlehen: Restschuld auf der Detailseite")
check("Gehört zu Immobilie" in c.get("/e/vertraege/neu").get_data(as_text=True), "Vertrag kann einer Immobilie zugeordnet werden")

# Mieteingänge
vormonat = portal.add_months(dt.date(HEUTE.year, HEUTE.month, 1), -1)
check(c.get("/immobilien/mieteingaenge").status_code == 200, "Seite Mieteingänge")
r = post(c, T, "/immobilien/mieteingang", dict(mv=str(mv_v), monat=vormonat.isoformat()[:7], aktion="bezahlt"))
z = db().execute("SELECT * FROM mietzahlungen WHERE mietverhaeltnis_id=?", (mv_v,)).fetchone()
check(r.status_code == 302 and z and z["status"] == "bezahlt" and z["ist"] == "1250.00", "Miete als eingegangen markieren")
kal = c.get("/kalender").get_data(as_text=True)
check("noch nicht eingegangen" in kal, "Offene Miete steht im Fristenkalender")
check(f"Miete {immobilien.kategorie_text(vormonat)} noch nicht" not in kal, "… bezahlter Monat nicht mehr")
check("Energieausweis läuft ab" in kal and "Anschlussfinanzierung angehen" in kal, "Energieausweis und Zinsbindung im Kalender")
check(f"Nebenkostenabrechnung {VJ} erstellen" in kal, "Erinnerung: Nebenkostenabrechnung fürs Vorjahr erstellen")
check(mail_modul.kategorie(dict(modul="immobilien", link_entity="darlehen")) == "immobilien", "Eigene Mail-Kategorie")

# Nebenkostenabrechnung für den Mieter
seite = c.get(f"/immobilien/mietvertrag/{mv_v}/abrechnung?jahr={VJ}").get_data(as_text=True)
check("1.300,00 €" in seite and "3.000,00 €" in seite and "Guthaben" in seite and "1.700,00 €" in seite,
      "NK-Abrechnung: Kosten 1.300 − Vorauszahlungen 3.000 = Guthaben 1.700")
check("Reparatur" not in seite.split("abrechnung")[-1] and "300,00 €" in seite, "… ohne Reparatur, mit § 35a-Anteil")
seite = c.get(f"/immobilien/mietvertrag/{mv_v}/abrechnung?jahr={VJ}&vz=1000").get_data(as_text=True)
check("Nachzahlung" in seite and "300,00 €" in seite, "NK-Abrechnung mit abweichenden Vorauszahlungen")
r = post(c, T, f"/immobilien/mietvertrag/{mv_v}/abrechnung", dict(jahr=str(VJ)))
nk = db().execute("SELECT * FROM nk_abrechnungen WHERE mietverhaeltnis_id=?", (mv_v,)).fetchone()
check(r.status_code == 302 and nk and nk["ergebnis"] == "-1700.00" and nk["art"] == immobilien.NK_ART_ERSTELLT,
      "NK-Abrechnung speichern")
check(f"Nebenkostenabrechnung {VJ} erstellen" not in c.get("/kalender").get_data(as_text=True),
      "… Erinnerung verschwindet nach dem Speichern")
r = c.get(f"/immobilien/mietvertrag/{db().execute('SELECT id FROM mietverhaeltnisse WHERE partei=?', ('Erika Mustermann',)).fetchone()[0]}/abrechnung")
check(r.status_code == 302 and "nk_abrechnungen" in r.headers["Location"], "Als Mieter: Abrechnung erfassen statt erstellen")

# Jahresübersicht (Anlage V)
seite = c.get(f"/immobilien/{o_v}/jahr/{VJ}").get_data(as_text=True)
check("15.000,00 €" in seite and "12.000,00 €" in seite and "3.000,00 €" in seite, "Anlage V: Einnahmen 15.000 (12.000 kalt + 3.000 Umlagen)")
check("5.280,00 €" in seite, "Anlage V: AfA 2 % von 264.000 €")
check("2.420,00 €" in seite, "Anlage V: Überschuss 15.000 − 7.300 − 5.280 = 2.420")
csvtext = c.get(f"/immobilien/{o_v}/jahr/{VJ}?format=csv").get_data(as_text=True)
check("2420,00" in csvtext and "Schuldzinsen" in csvtext, "Anlage V als CSV")

# Mieterhöhung
r = post(c, T, f"/immobilien/mietvertrag/{mv_v}/erhoehung", dict(kaltmiete="1.050", ab=HEUTE.isoformat(), nk_vz="150",
                                                                hk_vz="100", grund="Mietspiegel"))
mv = db().execute("SELECT * FROM mietverhaeltnisse WHERE id=?", (mv_v,)).fetchone()
check(mv["kaltmiete"] == "1050.00" and "1.000,00 € → 1.050,00 €" in (mv["mietverlauf"] or ""), "Mieterhöhung mit Mietverlauf")

# Notfallordner, Versicherungen, Privates
seite = c.get("/notfallordner").get_data(as_text=True)
check("Haus und Immobilien" in seite and "Keller, links neben der Treppe" in seite and "Musterbank" in seite,
      "Notfallordner: Haupthahn, Mieter, Darlehen")
check("Haus- und Grundbesitzerhaftpflicht" in c.get("/versicherungen").get_data(as_text=True),
      "Lückencheck: Haus- und Grundbesitzerhaftpflicht bei Vermietung")
post(p, PT, "/e/immobilien/neu", dict(bezeichnung="Geheimwohnung", rolle="vermietet", sichtbarkeit=portal.PRIVAT,
                                      status="aktiv"))
check("Geheimwohnung" in p.get("/immobilien").get_data(as_text=True)
      and "Geheimwohnung" not in c.get("/immobilien").get_data(as_text=True), "Privates Objekt nur für die Partnerin")
check(post(c, T, f"/e/mietverhaeltnisse/{mv_v}/loeschen", {}).status_code == 302
      and db().execute("SELECT COUNT(*) FROM mietzahlungen").fetchone()[0] == 0, "Mietvertrag löschen nimmt Mieteingänge mit")

print("KFZ")
import kfz  # noqa: E402
check(c.get("/kfz").status_code == 200 and "Erstes Fahrzeug anlegen" in c.get("/kfz").get_data(as_text=True),
      "KFZ-Übersicht ohne Fahrzeuge")
r = post(c, T, "/e/fahrzeuge/neu", dict(bezeichnung="Familienauto", fahrzeugart="PKW", hersteller="VW", modell="Golf",
                                        kennzeichen="AB-CD 123", fin="WVWZZZ1KZ0W000001", antrieb="Benzin", person_id="1",
                                        status="aktiv", sichtbarkeit="gemeinsam",
                                        kaufdatum=(HEUTE - dt.timedelta(days=365)).isoformat(), km_kauf="20.000",
                                        km_stand="35.000", km_stand_datum=HEUTE.isoformat(),
                                        hu_bis=(HEUTE + dt.timedelta(days=20)).isoformat(), hu_intervall="24",
                                        naechste_inspektion_km="40000", inspektion_monate="12", inspektion_km="30000",
                                        reifenwechsel="ja", steuer_jahr="120", fahrleistung_versicherung="10000",
                                        kaufpreis="25.000", restwert="20.000", pannenhilfe="Automobilclub",
                                        zweitschluessel="Schlüsselkasten Flur", papiere="Ordner Auto"))
check(r.status_code == 302, "Fahrzeug anlegen")
r = post(c, T, "/e/fahrzeuge/neu", dict(bezeichnung="Motorrad", fahrzeugart="Motorrad / Roller", kennzeichen="AB-XY 9",
                                        person_id="1", status="aktiv", sichtbarkeit="gemeinsam",
                                        reifenwechsel="nein (Ganzjahresreifen)"))
check(r.status_code == 302, "Zweites Fahrzeug für dieselbe Person")
f1 = db().execute("SELECT id FROM fahrzeuge WHERE bezeichnung='Familienauto'").fetchone()[0]
f2 = db().execute("SELECT id FROM fahrzeuge WHERE bezeichnung='Motorrad'").fetchone()[0]
seite = c.get(f"/e/personen/1").get_data(as_text=True)
check("Familienauto" in seite and "Motorrad" in seite, "Person zeigt beide Fahrzeuge")
check(post(c, T, "/e/vertraege/neu", dict(bezeichnung="Kfz-Versicherung Golf", kategorie="KFZ", anbieter="Muster Versicherung",
                                          vertragsnummer="KFZ-4711", sparte="Kfz-Haftpflicht / Kasko", fahrzeug_id=str(f1),
                                          schadenhotline="0123 456789", status="aktiv", beitrag="600", zahlweise="jährlich",
                                          beginn=(HEUTE - dt.timedelta(days=100)).isoformat(), sichtbarkeit="gemeinsam")
           ).status_code == 302, "Kfz-Versicherung mit Fahrzeug verknüpfen")
seite = c.get(f"/e/fahrzeuge/{f1}").get_data(as_text=True)
check("Kfz-Versicherung Golf" in seite and "60,00 €" in seite, "Detail: Versicherung + Steuer = 60 € feste Kosten / Monat")
check("geschätzt aus der Fahrleistung" in seite, "Inspektion nach km wird aus der Fahrleistung geschätzt")
check("bei der Versicherung sind 10.000 km angegeben" in seite, "Warnung: mehr gefahren als bei der Versicherung")
check("5.000,00 €" in seite, "Wertverlust Kaufpreis − Wert heute")
# Tankbuch: Verbrauch von voll bis voll, km-Stand wird ins Fahrzeug übernommen
for tage, km, liter, euro in ((30, "35.000", "40", "70"), (20, "35.500", "35", "63"), (10, "36.000", "30", "54")):
    post(c, T, "/e/kfz_tanken/neu", dict(fahrzeug_id=str(f1), datum=(HEUTE - dt.timedelta(days=tage)).isoformat(),
                                         km_stand=km, menge=liter, betrag=euro, voll="ja", sichtbarkeit="gemeinsam"))
check(db().execute("SELECT COUNT(*) FROM kfz_tanken").fetchone()[0] == 3, "Drei Tankvorgänge erfasst")
liste = c.get("/e/kfz_tanken").get_data(as_text=True)
check("7,0 l" in liste and "6,0 l" in liste and "1,800 € / l" in liste, "Verbrauch je Tankfüllung und Preis pro Liter")
check(all(x in liste for x in ("187,00 €", "1.000 km", "0,12 €", "11,70 € pro 100 km")),
      "Tankbuch: Gesamtkosten, Kilometer und Kosten pro km (ohne die erste Füllung)")
_s = c.get("/e/kfz_tanken?q=36.000").get_data(as_text=True)
check("54,00 €" in _s and "1 Tankvorgang" in _s and "ab dem zweiten Tankvorgang" in _s, "… ein einzelner Tankvorgang: noch keine Kilometer")
check("Gesamtkilometer" not in c.get("/e/kfz_tanken?q=gibtsnicht").get_data(as_text=True)
      and "Gesamtkilometer" not in c.get("/e/fahrzeuge").get_data(as_text=True), "… nur im Tankbuch und nur mit Einträgen")
_za = [dict(fahrzeug_id=f, km_stand=k, betrag=b) for f, k, b in ((1, 100, 50), (1, 600, 40), (1, 1100, 60), (2, 9000, 30), (2, 9500, 50))]
_e = portal.kfz.tank_summen(_za, _za)
check((_e["kosten"], _e["km"], round(_e["je_km"], 3)) == (230, 1500, 0.1), "… mehrere Fahrzeuge getrennt gerechnet")
check(portal.kfz.tank_summen([_za[0], _za[2]], _za)["je_km"] == 0.1, "… gefilterte Zwischenfüllung zählt bei den Kosten pro km mit")
_tk = [dict(datum=d, km_stand=k, betrag=b, menge=m) for d, k, b, m in (("2026-12-31", 1000, 50, 30), ("2027-01-10", 1100, 40, 20),
       ("2027-02-20", 1510, 60, 35), ("2027-02-20", 1520, 10, 5))]
_m, _j = portal.kfz.tank_zeitraeume(_tk)
check([(x["titel"], x["kosten"], round(x["km"]), x["menge"]) for x in _m]
      == [("Februar 2027", 70, 210, 40), ("Januar 2027", 40, 310, 20), ("Dezember 2026", 50, 0, 30)],
      f"Tankbuch je Monat: Strecke über den Monatswechsel nach Tagen verteilt ({_m})")
check([(x["titel"], x["kosten"], round(x["km"])) for x in _j] == [("2027", 110, 520), ("2026", 50, 0)], "… und je Jahr")
_vd, _tage = portal.kfz.verlauf_diagramm, [HEUTE + dt.timedelta(days=i) for i in range(3)]
check(_vd([(HEUTE, 7.0)], None, 1, "l") is None and len(_vd([(d, 1.8) for d in _tage], 1.8, 3, "€")["punkte"]) == 3
      and len(_vd([(HEUTE, 7.0), (HEUTE, 8.0)], 7.5, 1, "l")["punkte"]) == 2, "… Diagramm: einzelner, gleiche und gleichzeitige Werte")
_d = _vd(list(zip(_tage, (7.0, 9.3, 8.2))), 8.1, 1, "l")
check(all(_d["oben"] <= p["y"] <= _d["unten"] and _d["links"] <= p["x"] <= _d["rechts"] for p in _d["punkte"])
      and _d["punkte"][1]["y"] < _d["punkte"][2]["y"] < _d["punkte"][0]["y"], "… Werte liegen richtig im Diagramm")
check(liste.count("<polyline") == 2 and "Ø 6,5 l" in liste and "Je Monat" in liste and " style=" not in liste,
      "Tankbuch: Auswertung mit Verbrauch und Preis")
check("6,5 l" in c.get("/kfz").get_data(as_text=True), "Ø Verbrauch in der Übersicht")
check(db().execute("SELECT km_stand FROM fahrzeuge WHERE id=?", (f1,)).fetchone()[0] == 36000,
      "Höherer km-Stand aus dem Tankbuch ins Fahrzeug übernommen")
# Werkstatt: HU und Inspektion setzen die nächsten Termine im Fahrzeug
r = post(c, T, "/e/kfz_werkstatt/neu", dict(fahrzeug_id=str(f1), datum=HEUTE.isoformat(), art="HU/AU", km_stand="36.100",
                                            werkstatt="Prüfstelle", kosten="140", sichtbarkeit="gemeinsam"))
f = db().execute("SELECT * FROM fahrzeuge WHERE id=?", (f1,)).fetchone()
check(r.status_code == 302 and f["hu_bis"] == portal.add_months(HEUTE, 24).isoformat() and f["km_stand"] == 36100,
      "HU/AU-Eintrag setzt nächste HU (+24 Monate) und km-Stand")
post(c, T, "/e/kfz_werkstatt/neu", dict(fahrzeug_id=str(f1), datum=HEUTE.isoformat(), art="Inspektion", km_stand="36.100",
                                        werkstatt="Autohaus Muster", kosten="320", sichtbarkeit="gemeinsam"))
f = db().execute("SELECT * FROM fahrzeuge WHERE id=?", (f1,)).fetchone()
check(f["naechste_inspektion"] == portal.add_months(HEUTE, 12).isoformat() and f["naechste_inspektion_km"] == 66100,
      "Inspektion setzt nächste Inspektion nach Intervall (12 Monate / 30.000 km)")
check("460,00 €" in c.get(f"/e/fahrzeuge/{f1}").get_data(as_text=True), "Werkstattkosten im Jahr")
# km-Stand schnell eintragen
check(post(c, T, f"/kfz/{f1}/km", dict(km="36.500")).status_code == 302
      and db().execute("SELECT km_stand FROM fahrzeuge WHERE id=?", (f1,)).fetchone()[0] == 36500, "km-Stand schnell eintragen")
post(c, T, f"/kfz/{f1}/km", dict(km="1000"))
check(db().execute("SELECT km_stand FROM fahrzeuge WHERE id=?", (f1,)).fetchone()[0] == 36500, "… kleinerer Stand abgewiesen")
# Reifen
post(c, T, "/e/kfz_reifen/neu", dict(fahrzeug_id=str(f1), bezeichnung="Sommerreifen Alu", saison="Sommer",
                                     status="montiert", profil_mm="2,5", profil_datum=HEUTE.isoformat(), dot="2319",
                                     sichtbarkeit="gemeinsam"))
post(c, T, "/e/kfz_reifen/neu", dict(fahrzeug_id=str(f1), bezeichnung="Winterreifen Stahl", saison="Winter",
                                     status="eingelagert", lagerort="Keller", sichtbarkeit="gemeinsam"))
fz_test = dict(fahrzeugart="PKW", reifenwechsel="ja", _reifen=[dict(saison="Sommer", status="montiert"),
                                                                 dict(saison="Winter", status="eingelagert")])
check(kfz.reifenwechsel(fz_test, dt.date(2026, 9, 1)) == (dt.date(2026, 10, 15), "Winterreifen aufziehen"),
      "Reifenwechsel: im Herbst an Winterreifen erinnern")
fz_test["_reifen"] = [dict(saison="Sommer", status="eingelagert"), dict(saison="Winter", status="montiert")]
check(kfz.reifenwechsel(fz_test, dt.date(2026, 11, 1)) == (dt.date(2027, 4, 15), "Sommerreifen aufziehen"),
      "… und im Frühjahr an Sommerreifen")
check(kfz.reifenwechsel(dict(fz_test, reifenwechsel="nein (Ganzjahresreifen)"), dt.date(2026, 11, 1)) is None,
      "… nicht bei Ganzjahresreifen")
check(kfz.dot_jahr("2319") == 2019 and kfz.dot_jahr("abc") is None, "DOT-Nummer → Herstellungsjahr")
seite = c.get(f"/e/fahrzeuge/{f1}").get_data(as_text=True)
check("nur noch 2,5 mm Profil" in seite, "Warnung: zu wenig Profil")
kal = c.get("/kalender").get_data(as_text=True)
check("Reifen erneuern" in kal and "Inspektion fällig" in kal, "Fahrzeug-Fristen im Kalender")
check(mail_modul.kategorie(dict(modul="kfz", link_entity="fahrzeuge")) == "kfz", "Eigene Mail-Kategorie für Fahrzeuge")
# Termin zum Fahrzeug, Schadenfall mit Fahrzeug
post(c, T, "/e/termine/neu", dict(titel="Klimaservice", datum=(HEUTE + dt.timedelta(days=10)).isoformat(),
                                  fahrzeug_id=str(f1), kategorie="Fahrzeug", sichtbarkeit="gemeinsam", status="offen"))
check("Klimaservice" in c.get("/kfz").get_data(as_text=True), "Termin zum Fahrzeug in der KFZ-Übersicht")
# Übersicht, Notfallordner, Versicherungs-Check
check("Fahrzeuge darin enthalten" in c.get("/").get_data(as_text=True), "Übersicht: Fahrzeugkosten bei den Ausgaben")
seite = c.get("/notfallordner").get_data(as_text=True)
check("Fahrzeuge" in seite and "AB-CD 123" in seite and "KFZ-4711" in seite and "Schlüsselkasten Flur" in seite,
      "Notfallordner: Fahrzeug, Versicherungsnummer, Zweitschlüssel")
seite = c.get("/versicherungen").get_data(as_text=True)
check("noch keine Versicherung verknüpft" in seite and "Motorrad" in seite, "Lückencheck: Fahrzeug ohne Versicherung")
# Privat und Löschen
post(p, PT, "/e/fahrzeuge/neu", dict(bezeichnung="Geheimflitzer", status="aktiv", sichtbarkeit=portal.PRIVAT))
check("Geheimflitzer" in p.get("/kfz").get_data(as_text=True)
      and "Geheimflitzer" not in c.get("/kfz").get_data(as_text=True), "Privates Fahrzeug nur für die Partnerin")
check(post(c, T, f"/e/fahrzeuge/{f1}/loeschen", {}).status_code == 302
      and db().execute("SELECT COUNT(*) FROM kfz_tanken").fetchone()[0] == 0
      and db().execute("SELECT fahrzeug_id FROM vertraege WHERE vertragsnummer='KFZ-4711'").fetchone()[0] is None,
      "Fahrzeug löschen: Tankbuch weg, Vertrag bleibt ohne Zuordnung")

print("Übersicht: meine Zahlen und Haushalt")
check(post(c, T, "/e/personen/neu", dict(vorname="Erika", nachname="Mustermann")).status_code == 302, "Zweite Person")
erika = db().execute("SELECT id FROM personen WHERE vorname='Erika'").fetchone()[0]
admin_id = db().execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
seite = c.get("/?ansicht=meine").get_data(as_text=True)
check("keine Person zugeordnet" in seite and "des Haushalts" in seite, "Ohne zugeordnete Person: Haushaltszahlen mit Hinweis")
d_ = db()
d_.execute("UPDATE users SET person_id=1 WHERE id=?", (admin_id,))
d_.commit()
post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Erikas Firma", art="Vollzeit", person_id=str(erika), status="aktiv",
                                    netto_monat="3.333", gehaelter_jahr="12", sichtbarkeit="gemeinsam"))
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Erikas Handy", kategorie="Handy & Internet", person_id=str(erika),
                                    status="aktiv", beitrag="77,77", zahlweise="monatlich", sichtbarkeit="gemeinsam",
                                    beginn=HEUTE.isoformat()))
post(c, T, "/e/konten/neu", dict(bezeichnung="Haushaltskonto", kontoart="Girokonto", person_id="1",
                                 person2_id=str(erika), status="aktiv", sichtbarkeit="gemeinsam"))
hk = db().execute("SELECT id FROM konten WHERE bezeichnung='Haushaltskonto'").fetchone()[0]
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Stromvertrag gemeinsam", kategorie="Haus & Wohnung", konto_id=str(hk),
                                    status="aktiv", beitrag="99,99", zahlweise="monatlich", sichtbarkeit="gemeinsam",
                                    beginn=HEUTE.isoformat()))
meine = c.get("/?ansicht=meine").get_data(as_text=True)
check("Deine Einnahmen" in meine and "3.333,00 €" not in meine and "Erikas Handy" not in meine
      and "Stromvertrag gemeinsam" not in meine, "Meine Zahlen: ohne Einnahmen/Verträge der anderen Person und ohne gemeinsame")
check("Gemeinsame Haushaltsausgaben" in meine and "Gemeinsam / keiner Person" not in meine,
      "Meine Zahlen: Haushaltsausgaben nur als Hinweis mit Link")
haus = c.get("/?ansicht=haushalt").get_data(as_text=True)
check("des Haushalts" in haus and "3.333,00 €" in haus and "Erikas Handy" in haus and "Gemeinsam / keiner Person" in haus
      and "99,99 €" in haus, "Haushalt auf Wunsch: alle Posten und Aufteilung je Person")
check("des Haushalts" in c.get("/").get_data(as_text=True), "Gewählte Ansicht wird gemerkt")
c.get("/?ansicht=meine")
check("Deine Einnahmen" in c.get("/").get_data(as_text=True), "… und lässt sich zurückschalten")
ctx_ = None
with portal.app.test_request_context("/"):
    from flask import session as s_
    s_["uid"] = admin_id
    ctx_ = portal.build_context()
    im_, kz_ = portal.immobilien.summen(ctx_), portal.kfz.summen(ctx_)
    posten_ = portal.bilanz_posten(ctx_, im_, kz_)
    alt_aus = sum(v["_monat"] for v in ctx_[0]["vertraege"] if v.get("status") in ("aktiv", "gekündigt")) \
        + sum(k.get("_gebuehr_monat") or 0 for k in ctx_[0]["konten"]) + im_["aus"] + kz_["aus"]
    alt_ein = sum(e["_monat"] for e in ctx_[0]["einkommen"]) + im_["ein"]
check(abs(sum(x["betrag"] for x in posten_ if x["art"] == "aus") - alt_aus) < 0.01
      and abs(sum(x["betrag"] for x in posten_ if x["art"] == "ein") - alt_ein) < 0.01,
      "Haushalt: Summe aller Posten = bisherige Gesamtsumme (nichts fehlt, nichts doppelt)")
d_.execute("UPDATE users SET person_id=NULL WHERE id=?", (admin_id,))
d_.execute("DELETE FROM portal_settings WHERE key LIKE 'uebersicht_ansicht:%'")
d_.commit()

print("Rechnungen")
import rechnungen  # noqa: E402
J = HEUTE.year
check(c.get("/rechnungen").status_code == 200 and c.get("/rechnungen/steuer").status_code == 200, "Rechnungen-Seiten öffnen")
kauf = portal.add_months(HEUTE, -23)
check(post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Waschmaschine", datum=kauf.isoformat(), haendler="Elektromarkt",
                                           betrag="649,00", kategorie="Haushaltsgeräte", garantie_monate="24",
                                           seriennummer="SN-123", status="aktiv", steuerart=rechnungen.KEINE,
                                           sichtbarkeit="gemeinsam")).status_code == 302, "Kauf mit Garantie anlegen")
wm = db().execute("SELECT id FROM rechnungen WHERE bezeichnung='Waschmaschine'").fetchone()[0]
seite = c.get("/rechnungen").get_data(as_text=True)
check("Waschmaschine" in seite and portal.fmt_date(portal.add_months(kauf, 24)) in seite,
      "Garantie bis = Kaufdatum + 24 Monate in der Übersicht")
check("Garantie endet" in c.get("/kalender").get_data(as_text=True), "Garantieende als Frist im Kalender")
check(mail_modul.kategorie(dict(modul="rechnungen", link_entity="rechnungen")) == "rechnungen",
      "Eigene Mail-Kategorie für Rechnungen")
post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Kopfhörer online", datum=HEUTE.isoformat(), betrag="99",
                                     rueckgabe_bis=(HEUTE + dt.timedelta(days=14)).isoformat(), status="aktiv",
                                     steuerart=rechnungen.KEINE, sichtbarkeit="gemeinsam"))
check("Rückgabe noch möglich" in c.get("/rechnungen").get_data(as_text=True), "Rückgabefrist in der Übersicht")
# Steuer: Werbungskosten mit beruflichem Anteil, Krankheitskosten mit Erstattung, § 35a nur Arbeitskosten
post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Laptop", datum=f"{J}-03-01", betrag="1.000", person_id="1",
                                     steuerart=rechnungen.WERBUNG, beruf_anteil="50", status="aktiv",
                                     sichtbarkeit="gemeinsam"))
post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Gleitsichtglas", datum=f"{J}-04-01", betrag="400", erstattet="100",
                                     person_id="1", steuerart=rechnungen.KRANK, status="aktiv",
                                     sichtbarkeit=portal.PRIVAT))
post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Heizungsreparatur", datum=f"{J}-05-01", betrag="1.500",
                                     arbeitskosten="1.000", zahlungsart="Überweisung", steuerart=rechnungen.HANDWERK,
                                     status="aktiv", sichtbarkeit="gemeinsam"))
post(c, T, "/e/rechnungen/neu", dict(bezeichnung="Fensterputzer", datum=f"{J - 1}-12-20", bezahlt_am=f"{J}-01-05",
                                     betrag="200", zahlungsart="bar", steuerart=rechnungen.HAUSHALT, status="aktiv",
                                     sichtbarkeit="gemeinsam"))
st_seite = c.get(f"/rechnungen/steuer/{J}").get_data(as_text=True)
check("500,00 €" in st_seite and "300,00 €" in st_seite, "Werbungskosten 50 % von 1.000 €, Brille 400 − 100 € erstattet")
check("200,00 €" in st_seite, "Handwerker: 20 % von 1.000 € Arbeitskosten = 200 € Ermäßigung")
check("Arbeitskosten fehlen" in st_seite and "bar bezahlt" in st_seite and "kein Beleg verknüpft" in st_seite,
      "Hinweise: Arbeitskosten fehlen, Barzahlung, Beleg fehlt")
check("Fensterputzer" in st_seite, "Bezahlt im neuen Jahr → zählt im Jahr der Zahlung")
check("noch 730,00 € bis zum Pauschbetrag" in st_seite, "Vergleich mit dem Arbeitnehmer-Pauschbetrag")
check("Gleitsichtglas" in c.get(f"/rechnungen/steuer/{J}").get_data(as_text=True)
      and "Gleitsichtglas" not in p.get(f"/rechnungen/steuer/{J}").get_data(as_text=True),
      "Private Arztrechnung nicht bei der Partnerin")
csv_ = c.get(f"/rechnungen/steuer/{J}?format=csv").get_data(as_text=True)
check("Laptop" in csv_ and "Heizungsreparatur" in csv_ and "ohne Gewähr" in csv_, "CSV für den Steuerberater")
seite = c.get(f"/e/rechnungen/{db().execute('SELECT id FROM rechnungen WHERE bezeichnung=?', ('Laptop',)).fetchone()[0]}"
              ).get_data(as_text=True)
check("über mehrere Jahre abgeschrieben" in seite and "Noch kein Beleg verknüpft" in seite,
      "Detail: Hinweis Arbeitsmittel über 952 € und fehlender Beleg")
post(c, T, f"/e/rechnungen/{wm}/bearbeiten", dict(bezeichnung="Waschmaschine", datum=kauf.isoformat(), betrag="649",
                                                  garantie_monate="24", status="erledigt / Gerät weg",
                                                  steuerart=rechnungen.KEINE, sichtbarkeit="gemeinsam"))
check("Waschmaschine" not in c.get("/rechnungen").get_data(as_text=True), "Erledigt: keine Garantie-Erinnerung mehr")

print("Altersvorsorge")
import altersvorsorge as av  # noqa: E402
check(av.regelaltersgrenze(dt.date(1960, 5, 10)) == (66, 4) and av.regelaltersgrenze(dt.date(1970, 1, 1)) == (67, 0)
      and av.regelaltersgrenze(dt.date(1950, 3, 3)) == (65, 4), "Regelaltersgrenze nach Geburtsjahr")
check(av.rentenbeginn(dt.date(1970, 5, 10)) == dt.date(2037, 6, 1)
      and av.rentenbeginn(dt.date(1970, 5, 1)) == dt.date(2037, 5, 1), "Rentenbeginn: Monat nach der Altersgrenze")
check(c.get("/altersvorsorge").status_code == 200, "Altersvorsorge-Seite öffnen")
geb = dt.date(HEUTE.year - 66, 12, 31)  # Rentenbeginn in gut einem Jahr bzw. bald
post(c, T, "/e/personen/neu", dict(vorname="Rosi", nachname="Rente", geburtsdatum=geb.isoformat()))
erika = db().execute("SELECT id FROM personen WHERE vorname='Rosi'").fetchone()[0]
post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Muster GmbH", art="Vollzeit", person_id=str(erika), netto_monat="2.500",
                                   gehaelter_jahr="12", status="aktiv", sichtbarkeit="gemeinsam"))
check(post(c, T, "/e/vorsorge/neu", dict(bezeichnung="Gesetzliche Rente Rosi", art=av.GESETZLICH, person_id=str(erika),
                                         rente_prognose="1.250", rente_bisher="1.100", stand_datum=HEUTE.isoformat(),
                                         status=av.LAEUFT, sichtbarkeit="gemeinsam")).status_code == 302,
      "Gesetzliche Rente anlegen")
post(c, T, "/e/vorsorge/neu", dict(bezeichnung="ETF-Sparplan", art=av.DEPOT, person_id=str(erika), wert_aktuell="3.000",
                                   beitrag="100", zahlweise="monatlich", status=av.LAEUFT, sichtbarkeit="gemeinsam",
                                   stand_datum=portal.add_months(HEUTE, -20).isoformat()))
seite = c.get("/altersvorsorge").get_data(as_text=True)
check("Rosi" in seite and "1.250,00 €" in seite and "Rentenlücke" in seite, "Übersicht zeigt Rente und Rentenlücke")
check("Stand veraltet" in seite, "Veralteter Stand wird gemeldet")
with portal.app.test_request_context("/"):
    from flask import session as s_
    s_["uid"] = admin_id
    ctx_ = portal.build_context()
    etf = [r for r in ctx_[0]["vorsorge"] if r["bezeichnung"] == "ETF-Sparplan"][0]
    x_ = [p_ for p_ in av.uebersicht(ctx_) if p_["name"].startswith("Rosi")][0]
    posten_ = portal.bilanz_posten(ctx_)
    fr_ = [f for f in portal.all_deadlines(ctx_, "altersvorsorge") if f["titel"].startswith("Rente beantragen")]
check(etf["_kapital"] > 3000 and abs(etf["_rente"] - etf["_kapital"] / 300) < 0.01, "Kapital hochgerechnet und verteilt")
check(abs(x_["bedarf"] - 2000) < 0.01 and abs(x_["netto_alter"] - (1000 + etf["_rente"])) < 0.01,
      "Rentenlücke: Bedarf 80 % vom Netto, Rente grob netto")
check(any(p_["entity"] == "vorsorge" and abs(p_["betrag"] - 100) < 0.01 for p_ in posten_),
      "Sparplan-Beitrag zählt als Ausgabe in der Übersicht")
check(len(fr_) == 1 and fr_[0]["datum"] == portal.add_months(av.rentenbeginn(geb), -3), "Frist: Rente beantragen")
check(mail_modul.kategorie(dict(modul="altersvorsorge", link_entity="vorsorge")) == "altersvorsorge",
      "Mail-Kategorie Altersvorsorge")
rid = db().execute("SELECT id FROM vorsorge WHERE bezeichnung='Gesetzliche Rente Rosi'").fetchone()[0]
check(c.get(f"/e/vorsorge/{rid}").status_code == 200 and "Rentenbeginn" in c.get(f"/e/vorsorge/{rid}").get_data(
    as_text=True), "Detailseite mit Rentenbeginn")
check("Altersvorsorge" in c.get("/notfallordner").get_data(as_text=True), "Altersvorsorge im Notfallordner")

print("Haushaltsbuch")
check(portal.fmt_money(477.145) in ("477,15 €", "477,14 €") and portal.fmt_money("1.800") == "1.800,00 €",
      "Berechnete Beträge mit drei Nachkommastellen richtig angezeigt")
import haushaltsbuch as hb  # noqa: E402
check(hb.zahl("-1.234,56") == -1234.56 and hb.zahl("1,234.56") == 1234.56 and hb.zahl("\u221212,30 €") == -12.3
      and hb.zahl("+5") == 5 and hb.zahl("1.000") == 1000 and hb.zahl("abc") is None, "Beträge in allen Schreibweisen")
check(hb.datum("05.03.26") == dt.date(2026, 3, 5) and hb.datum("2026-03-05") == dt.date(2026, 3, 5),
      "Datum kurz und lang")
J0 = HEUTE.replace(day=1)
M1 = portal.add_months(J0, -1)  # Vormonat
d1, d2 = M1.replace(day=3).strftime("%d.%m.%Y"), M1.replace(day=10).strftime("%d.%m.%Y")
CSV_A = ("\ufeff\"Konto\";\"Girokonto Max\"\n\"Kontostand vom\";\"1.000,00 €\"\n\n"
         "\"Buchungsdatum\";\"Wertstellung\";\"Status\";\"Zahlungspflichtige*r\";\"Zahlungsempfänger*in\";"
         "\"Verwendungszweck\";\"Umsatztyp\";\"IBAN\";\"Betrag (€)\"\n"
         f"\"{d1}\";\"{d1}\";\"Gebucht\";\"Max Mustermann\";\"Supermarkt Nord 123\";\"Einkauf\";\"Ausgang\";\"\";\"-54,20\"\n"
         f"\"{d1}\";\"{d1}\";\"Gebucht\";\"Max Mustermann\";\"Supermarkt Nord 456\";\"Einkauf\";\"Ausgang\";\"\";\"-54,20\"\n"
         f"\"{d2}\";\"{d2}\";\"Gebucht\";\"Max Mustermann\";\"Stromwerk Muster\";\"Abschlag VN 778899\";\"Ausgang\";\"\";\"-80,00\"\n"
         f"\"{d2}\";\"{d2}\";\"Gebucht\";\"Muster GmbH\";\"Max Mustermann\";\"Lohn\";\"Eingang\";\"\";\"2.500,00\"\n"
         f"\"{d2}\";\"{d2}\";\"Vorgemerkt\";\"Max Mustermann\";\"Café Ecke\";\"Kaffee\";\"Ausgang\";\"\";\"-3,50\"\n")
f_, rows_, skip_ = hb.lese_csv(CSV_A)
check(f_ and len(rows_) == 4 and skip_ == 1 and rows_[0]["empfaenger"] == "Supermarkt Nord 123"
      and rows_[3]["empfaenger"] == "Muster GmbH" and rows_[3]["betrag"] == 2500, "CSV mit Vorspann, Status und Zahler")
CSV_B = ("Umsätze Girokonto;\n\nBuchung;Wertstellungsdatum;Auftraggeber/Empfänger;Buchungstext;Verwendungszweck;"
         "Saldo;Währung;Betrag;Währung\n" f"{d1};{d1};Bäckerei Korn;Lastschrift;Brötchen;100,00;EUR;-4,80;EUR\n")
CSV_C = ('"Buchungstag";"Wertstellung (Valuta)";"Vorgang";"Buchungstext";"Umsatz in EUR";\n'
         f'"{d1}";"{d1}";"Lastschrift / Belastung";"Auftraggeber: Buchladen am Markt Buchungstext: Roman Ref. 1X";"-12,99";\n'
         '"Alter Kontostand";"1.000,00 EUR";\n')
CSV_D = ('"Datum","Uhrzeit","Zeitzone","Name","Typ","Status","Währung","Brutto","Gebühr","Netto","Transaktionscode"\n'
         f'"{d1}","10:00:00","CET","Spielwaren Online","Handyzahlung","Abgeschlossen","EUR","-19,99","0,00","-19,99","AB1"\n'
         f'"{d1}","10:00:00","CET","","Bankgutschrift auf PayPal-Konto","Abgeschlossen","EUR","19,99","0,00","19,99","AB2"\n'
         f'"{d1}","11:00:00","CET","Shop USA","Handyzahlung","Abgeschlossen","USD","-10,00","0,00","-10,00","AB3"\n')
b_, c_, d_r = hb.lese_csv(CSV_B)[1], hb.lese_csv(CSV_C)[1], hb.lese_csv(CSV_D)
check(len(b_) == 1 and b_[0]["empfaenger"] == "Bäckerei Korn" and b_[0]["betrag"] == -4.8, "CSV mit Auftraggeber/Empfänger")
check(len(c_) == 1 and c_[0]["empfaenger"] == "Buchladen am Markt", "Empfänger aus dem Buchungstext, Fußzeile ignoriert")
check(len(d_r[1]) == 2 and d_r[2] == 1 and d_r[1][1]["umbuchung"] and d_r[1][0]["ref"] == "AB1",
      "PayPal-Format: Aufladung = Umbuchung, Fremdwährung übersprungen")
check(hb.lese_csv("gar keine csv\n1;2;3")[0] is None, "Unbekannte Datei wird erkannt")
check(c.get("/haushaltsbuch").status_code == 200 and c.get("/haushaltsbuch/import").status_code == 200
      and c.get("/haushaltsbuch/sortieren").status_code == 200, "Haushaltsbuch-Seiten öffnen")
post(c, T, "/e/konten/neu", dict(bezeichnung="Girokonto HB", kontoart="Girokonto", person_id="1", status="aktiv",
                                 sichtbarkeit="gemeinsam"))
kb = db().execute("SELECT id FROM konten WHERE bezeichnung='Girokonto HB'").fetchone()[0]
post(c, T, "/e/vertraege/neu", dict(bezeichnung="Strom HB", kategorie="Energie (Strom, Gas, Wärme)",
                                    anbieter="Stromwerk Muster", vertragsnummer="778899", beitrag="80", zahlweise="monatlich",
                                    konto_id=str(kb), status="aktiv", sichtbarkeit="gemeinsam"))


def hochladen(text, name="umsatz.csv", konto=None):
    return c.post("/haushaltsbuch/import", data={"csrf": T, "konto_id": str(konto or kb),
                                                 "datei": (io.BytesIO(text.lstrip("\ufeff").encode("cp1252")), name)},
                  content_type="multipart/form-data")


r = hochladen(CSV_A)
anz = db().execute("SELECT COUNT(*) FROM buchungen WHERE konto_id=?", (kb,)).fetchone()[0]
check(r.status_code == 302 and anz == 4, "Import: 4 Umsätze übernommen (cp1252-Datei)")
hochladen(CSV_A)
check(db().execute("SELECT COUNT(*) FROM buchungen WHERE konto_id=?", (kb,)).fetchone()[0] == 4,
      "Zweiter Import derselben Datei: nichts doppelt")
strom = db().execute("SELECT * FROM buchungen WHERE empfaenger='Stromwerk Muster'").fetchone()
check(strom["kategorie"] == hb.FEST and strom["vertrag_id"], "Abbuchung des Stromvertrags erkannt")
lohn = db().execute("SELECT * FROM buchungen WHERE empfaenger='Muster GmbH'").fetchone()
check(lohn["art"] == "Einnahme" and lohn["kategorie"] == "Gehalt & Lohn", "Lohn als Einnahme erkannt")
seite = c.get("/haushaltsbuch/sortieren").get_data(as_text=True)
check("Supermarkt Nord 123" in seite, "Sortieren zeigt offene Umsätze")
ids_ = [str(x[0]) for x in db().execute("SELECT id FROM buchungen WHERE empfaenger='Supermarkt Nord 123'")]
post(c, T, "/haushaltsbuch/sortieren", {"kat_1": "Lebensmittel & Drogerie", "ids_1": ",".join(ids_), "regel_1": "1",
                                        "such_1": "Supermarkt Nord"})
check(db().execute("SELECT COUNT(*) FROM hb_regeln WHERE suchbegriff='Supermarkt Nord'").fetchone()[0] == 1
      and db().execute("SELECT kategorie FROM buchungen WHERE empfaenger='Supermarkt Nord 456'").fetchone()[0]
      == "Lebensmittel & Drogerie", "Regel angelegt und gleich auf die zweite Filiale angewendet")
hochladen(CSV_B)
check(db().execute("SELECT kategorie FROM buchungen WHERE empfaenger='Bäckerei Korn'").fetchone()[0] == hb.OFFEN,
      "Ohne Regel bleibt ein Umsatz unsortiert")
post(c, T, "/e/hb_budgets/neu", dict(kategorie="Lebensmittel & Drogerie", betrag="100", sichtbarkeit="gemeinsam"))
seite = c.get(f"/haushaltsbuch?monat={M1.year}-{M1.month:02d}").get_data(as_text=True)
check("Budget überschritten" in seite and "108,40 €" in seite, "Monatsübersicht mit Budget-Warnung")
with portal.app.test_request_context("/"):
    from flask import session as s_
    s_["uid"] = admin_id
    ctx_ = portal.build_context()
    sch_, n_ = hb.schnitt(ctx_[0]["buchungen"])
check(n_ >= 1 and abs(sch_ - (108.40 + 4.80) / n_) < 0.01, "Ø variable Ausgaben ohne Vertrag und ohne Einnahmen")
check("bleibt wirklich übrig" in c.get("/?ansicht=haushalt").get_data(as_text=True), "Startseite zeigt variable Ausgaben")
c.get("/?ansicht=meine")
bid = db().execute("SELECT id FROM buchungen WHERE empfaenger='Bäckerei Korn'").fetchone()[0]
check("Regel für" in c.get(f"/e/buchungen/{bid}").get_data(as_text=True), "Detailseite schlägt eine Regel vor")
post(c, T, f"/e/buchungen/{bid}/bearbeiten", dict(datum=M1.isoformat(), betrag="4,80", art="Ausgabe",
                                                   empfaenger="Bäckerei Korn", kategorie="Lebensmittel & Drogerie",
                                                   konto_id=str(kb), zahlungsart="Lastschrift", sichtbarkeit="gemeinsam"))
post(c, T, "/e/hb_regeln/neu", dict(suchbegriff="Bäckerei", feld=hb.REGEL_FELDER[0], kategorie="Restaurant, Café & Lieferdienst",
                                    richtung=hb.RICHTUNGEN[0], aktiv="ja"))
post(c, T, "/haushaltsbuch/regeln-anwenden", {"alle": "1"})
check(db().execute("SELECT kategorie FROM buchungen WHERE id=?", (bid,)).fetchone()[0] == "Lebensmittel & Drogerie",
      "Von Hand sortiert bleibt, auch wenn Regeln neu angewendet werden")
check(post(c, T, "/e/buchungen/neu", dict(datum=HEUTE.isoformat(), betrag="12", art="Ausgabe", empfaenger="Markt bar",
                                          kategorie="Lebensmittel & Drogerie", zahlungsart="bar",
                                          sichtbarkeit="nur für mich")).status_code == 302, "Ausgabe von Hand")
check("Markt bar" not in p.get("/e/buchungen?q=Markt").get_data(as_text=True), "Private Umsätze sieht die Partnerin nicht")
imp = db().execute("SELECT id FROM hb_importe WHERE datei='umsatz.csv' ORDER BY id LIMIT 1").fetchone()[0]
post(c, T, f"/haushaltsbuch/import/{imp}/loeschen", {})
check(db().execute("SELECT COUNT(*) FROM buchungen WHERE import_id=?", (imp,)).fetchone()[0] == 0,
      "Import rückgängig machen")

print("Paperless-Einstellungen im Portal")
import http.server  # noqa: E402
import threading  # noqa: E402
_pl_anfragen = []


class _FakePaperless(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        _pl_anfragen.append((self.path, self.headers.get("Authorization")))
        ok = self.headers.get("Authorization") == "Token geheim-123"
        body = b'{"count": 42, "results": []}' if ok else b'{"detail": "nein"}'
        self.send_response(200 if ok else 401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


_srv = http.server.HTTPServer(("127.0.0.1", 0), _FakePaperless)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
pl_url = f"http://127.0.0.1:{_srv.server_port}"
check(p.get("/admin/paperless").status_code in (302, 403), "Paperless-Einstellungen nur für Admins")
check(c.get("/admin/paperless").status_code == 200 and "nicht eingerichtet" in c.get("/admin/paperless").get_data(
    as_text=True), "Seite öffnen: noch nicht eingerichtet")
check("ungültig" not in post(c, T, "/admin/paperless", dict(aktion="speichern", paperless_url="kein-link",
                                                            paperless_token="x")).get_data(as_text=True)
      and not db().execute("SELECT 1 FROM portal_settings WHERE key='paperless_url'").fetchone(),
      "Ungültige Adresse wird nicht gespeichert")
post(c, T, "/admin/paperless", dict(aktion="speichern", paperless_url=pl_url + "/",
                                    paperless_public_url="https://paperless.example.com", paperless_token="geheim-123",
                                    paperless_ssl="1"))
gesp = dict(db().execute("SELECT key, value FROM portal_settings WHERE key LIKE 'paperless_%'").fetchall())
check(gesp.get("paperless_url") == pl_url and gesp.get("paperless_token") and "geheim-123" not in gesp["paperless_token"]
      and portal.decrypt(gesp["paperless_token"]) == "geheim-123", "Gespeichert, Token verschlüsselt")
c.get("/")
check(portal.PAPERLESS_URL == pl_url and portal.PAPERLESS_TOKEN == "geheim-123"
      and portal.PAPERLESS_PUBLIC_URL == "https://paperless.example.com", "Gilt sofort für das ganze Portal")
post(c, T, "/admin/paperless", dict(aktion="test"))
check("42 Dokumente" in c.get("/admin/paperless").get_data(as_text=True)
      and _pl_anfragen and _pl_anfragen[-1][1] == "Token geheim-123", "Verbindung testen schickt den Token an Paperless")
seite = c.get("/e/vertraege/1").get_data(as_text=True)
check("In Paperless suchen" in seite and "PAPERLESS_TOKEN" not in seite, "Vertragsseite bietet jetzt die Paperless-Suche an")
post(c, T, "/admin/paperless", dict(aktion="speichern", paperless_url=pl_url, paperless_token=""))
c.get("/")
check(portal.PAPERLESS_TOKEN == "geheim-123", "Token bleibt erhalten, wenn das Feld leer bleibt")
post(c, T, "/admin/paperless", dict(aktion="speichern", paperless_url=pl_url, paperless_token="falsch"))
post(c, T, "/admin/paperless", dict(aktion="test"))
check("lehnt den Zugriff ab" in c.get("/admin/paperless").get_data(as_text=True),
      "Falscher Token: verständliche Fehlermeldung")
post(c, T, "/admin/paperless", dict(aktion="zuruecksetzen"))
c.get("/")
check(portal.PAPERLESS_URL == portal.PAPERLESS_ENV["url"] and portal.PAPERLESS_TOKEN == portal.PAPERLESS_ENV["token"]
      and not db().execute("SELECT 1 FROM portal_settings WHERE key='paperless_url'").fetchone(),
      "Entfernen: wieder die Werte aus der Datei .env")
_srv.shutdown()

print("Module, Backup, Sicherheit")
check(post(c, T, "/module", {}).status_code == 302 and c.get("/e/vertraege").status_code == 404, "Modul ausschalten")
post(c, T, "/module", {"m_vertraege": "1"})
check(c.get("/e/vertraege").status_code == 200, "Modul wieder einschalten – Daten da")
r = c.get("/backup?art=komplett")
check(r.status_code == 200 and r.data[:2] == b"PK", "Komplett-Backup als ZIP")

print("Backup wiederherstellen")
import zipfile  # noqa: E402
_backup = r.data
check("WIEDERHERSTELLEN" in zipfile.ZipFile(io.BytesIO(_backup)).read("LIESMICH.txt").decode()
      or "Backup wiederherstellen" in zipfile.ZipFile(io.BytesIO(_backup)).read("LIESMICH.txt").decode(),
      "LIESMICH erklärt das Wiederherstellen im Portal")
check(portal.DATA_VOLUME in zipfile.ZipFile(io.BytesIO(_backup)).read("LIESMICH.txt").decode(),
      "LIESMICH nennt den Namen des Datenspeichers")
_anzahl = db().execute("SELECT COUNT(*) FROM personen").fetchone()[0]
post(c, T, "/e/personen/neu", {"vorname": "NachDemBackup"})
check(db().execute("SELECT COUNT(*) FROM personen").fetchone()[0] == _anzahl + 1, "Neuer Eintrag nach dem Backup")


def hochladen(daten, wort="WIEDERHERSTELLEN"):
    return c.post("/backup/wiederherstellen", data={"csrf": T, "bestaetigung": wort,
                                                     "datei": (io.BytesIO(daten), "backup.zip")},
                  content_type="multipart/form-data")


r = hochladen(_backup, wort="ja")
check(r.status_code == 302 and db().execute("SELECT COUNT(*) FROM personen").fetchone()[0] == _anzahl + 1,
      "Ohne Bestätigungswort wird nichts eingespielt")
check(hochladen(b"kein zip").status_code == 302 and "keine ZIP-Datei" in c.get("/backup").get_data(as_text=True),
      "Keine ZIP-Datei: verständliche Meldung")
_boese = io.BytesIO()
with zipfile.ZipFile(_boese, "w") as _z:
    _z.writestr("haushalt.db", "x")
    _z.writestr("encryption.key", "x")
    _z.writestr("../ausserhalb.txt", "x")
hochladen(_boese.getvalue())
check("unerwartete Datei" in c.get("/backup").get_data(as_text=True)
      and not os.path.exists(os.path.join(DATA, "..", "ausserhalb.txt")), "ZIP mit fremden Pfaden abgewiesen")
_fremd = io.BytesIO()
with zipfile.ZipFile(io.BytesIO(_backup)) as _alt, zipfile.ZipFile(_fremd, "w") as _z:
    for _n in _alt.namelist():
        _z.writestr(_n, portal.Fernet.generate_key() if _n == "encryption.key" else _alt.read(_n))
hochladen(_fremd.getvalue())
check("passt nicht zu den Daten" in c.get("/backup").get_data(as_text=True)
      and db().execute("SELECT COUNT(*) FROM personen").fetchone()[0] == _anzahl + 1,
      "Backup mit falschem Schlüssel abgewiesen")
check(not os.listdir(os.path.join(DATA, "sicherungen")) if os.path.isdir(os.path.join(DATA, "sicherungen")) else True,
      "Abgewiesene Backups erzeugen keine Sicherung")
_key_vorher = portal.ENC_KEY
r = hochladen(_backup)
check(r.status_code == 302 and "/login" in r.headers["Location"], "Backup eingespielt → neu anmelden")
check(db().execute("SELECT COUNT(*) FROM personen").fetchone()[0] == _anzahl, "Daten wieder auf dem Stand des Backups")
check(c.get("/backup").status_code == 302, "Nach dem Einspielen abgemeldet")
_fotos = [r["datei"] for r in db().execute("SELECT datei FROM bilder")]
check(_fotos and all(os.path.exists(os.path.join(DATA, "bilder", f)) for f in _fotos), "Fotos wiederhergestellt")
check(portal.ENC_KEY == _key_vorher and portal.decrypt(portal.encrypt("probe")) == "probe", "Schlüssel funktioniert")
check(db().execute("SELECT 1 FROM audit WHERE action='Backup wiederhergestellt'").fetchone() is not None,
      "Wiederherstellen steht im Protokoll")
c, T = login("admin", "admin12345")
check(bool(T) and c.get("/e/personen").status_code == 200, "Anmelden mit Zugang aus dem Backup")
_seite = c.get("/backup").get_data(as_text=True)
_sich = os.listdir(os.path.join(DATA, "sicherungen"))
check(len(_sich) == 1 and "Automatische Sicherungen" in _seite and _sich[0] in _seite,
      "Automatische Sicherung des vorherigen Stands angelegt")
_r = c.get(f"/backup/sicherung/{_sich[0]}")
with zipfile.ZipFile(io.BytesIO(_r.data)) as _z:
    _con = sqlite3.connect(":memory:")
    _tmp = os.path.join(DATA, "probe.db")
    open(_tmp, "wb").write(_z.read("haushalt.db"))
    check(sqlite3.connect(_tmp).execute("SELECT COUNT(*) FROM personen WHERE vorname='NachDemBackup'").fetchone()[0]
          == 1, "Sicherung enthält den Stand vor dem Einspielen")
    os.remove(_tmp)
check(c.get("/backup/sicherung/..%2Fhaushalt.db").status_code == 404, "Sicherungen: nur eigene Dateien abrufbar")
check(p.post("/backup/wiederherstellen", data={"csrf": "x"}).status_code in (400, 403), "Nur Admins dürfen einspielen")
check("Content-Security-Policy" in c.get("/").headers, "Sicherheits-Header gesetzt")
check(portal.app.test_client().get("/e/vertraege").status_code == 302, "Ohne Login → Anmeldeseite")

print("Korrekturen aus 1.12.1")
post(c, T, "/module", {f"m_{m}": "1" for m in portal.INSTALLED_MODULES})  # wieder alle Module einschalten
if "partnerin2" not in {r[0] for r in db().execute("SELECT username FROM users")}:
    post(c, T, "/benutzer", dict(username="partnerin2", password="partner12345",
                                 **{f"r_{m}": "bearbeiten" for m in portal.MODULES}))
p2, T2 = login("partnerin2", "partner12345")


def nr(antwort):
    return int(antwort.headers["Location"].rstrip("/").split("/")[-1])


def vertrag(**kw):
    return {**dict(bezeichnung="Test", kategorie="Sonstiges", status="aktiv", sichtbarkeit="gemeinsam",
                   zahlweise="monatlich"), **kw}


# „nur für mich“: Protokoll, Vorschläge, Import und Regeln
g1 = vertrag(bezeichnung="Geheimgeschenk", anbieter="Juwelier Geheim", sichtbarkeit=portal.PRIVAT, beitrag="99")
gid = nr(post(p2, T2, "/e/vertraege/neu", g1))
post(p2, T2, f"/e/vertraege/{gid}/bearbeiten", {**g1, "beitrag": "4711"})
_s = c.get("/protokoll").get_data(as_text=True)
check("Geheimgeschenk" not in _s and "4711.00" not in _s and portal.AUDIT_PRIVAT in _s,
      "Protokoll: private Einträge anderer ohne Namen und Werte")
check("Geheimgeschenk" not in c.get("/protokoll?q=4711.00").get_data(as_text=True)
      and "Keine Einträge" in c.get("/protokoll?q=Geheimgeschenk").get_data(as_text=True),
      "Protokoll: auch über die Suche nicht zu finden")
check("Juwelier Geheim" not in c.get("/e/vertraege/neu").get_data(as_text=True)
      and "Juwelier Geheim" in p2.get("/e/vertraege/neu").get_data(as_text=True),
      "Vorschläge beim Tippen: nur aus sichtbaren Einträgen")
post(p2, T2, f"/e/vertraege/{gid}/loeschen", {})
_s = c.get("/protokoll").get_data(as_text=True)
check("Geheimgeschenk" not in _s and "4711.00" not in _s, "Protokoll: auch nach dem Löschen nichts lesbar")
pk = nr(post(p2, T2, "/e/konten/neu", dict(bezeichnung="Partnerkonto", kontoart="Girokonto", status="aktiv",
                                           sichtbarkeit=portal.PRIVAT)))
_csv = f"Datum;Empfänger;Verwendungszweck;Betrag\n{HEUTE:%d.%m.%Y};Juwelier Privat;Ring;-500,00\n".encode()
p2.post("/haushaltsbuch/import", data=dict(csrf=T2, konto_id=str(pk), sichtbarkeit=portal.PRIVAT,
                                           datei=(io.BytesIO(_csv), "geheim.csv")), content_type="multipart/form-data")
_s = p2.get("/haushaltsbuch/sortieren").get_data(as_text=True)
_m = re.search(r'name="ids_([^"]+)" value="([^"]+)"', _s)
post(p2, T2, "/haushaltsbuch/sortieren", {f"kat_{_m.group(1)}": portal.haushaltsbuch.AUSGABE_KAT[0],
                                          f"ids_{_m.group(1)}": _m.group(2), f"such_{_m.group(1)}": "Juwelier Privat",
                                          f"regel_{_m.group(1)}": "1"})
check("Juwelier Privat" in p2.get("/e/hb_regeln").get_data(as_text=True)
      and "Juwelier Privat" not in c.get("/e/hb_regeln").get_data(as_text=True), "Regel aus privatem Umsatz ist privat")
check("geheim.csv" in p2.get("/haushaltsbuch/import").get_data(as_text=True)
      and "geheim.csv" not in c.get("/haushaltsbuch/import").get_data(as_text=True), "Privater Import ist privat")
check("Partnerkonto" not in c.get("/protokoll").get_data(as_text=True), "Import: privates Konto nicht im Protokoll")
_iid = db().execute("SELECT id FROM hb_importe WHERE datei='geheim.csv'").fetchone()[0]
check(post(c, T, f"/haushaltsbuch/import/{_iid}/loeschen", {}).status_code == 404, "Fremden privaten Import nicht löschbar")
# Update: vorhandene Regeln und Importe ohne Angabe
_d = db()
_d.execute("UPDATE hb_importe SET sichtbarkeit=NULL")
_d.execute("UPDATE hb_regeln SET sichtbarkeit=NULL")
_d.commit()
portal.init_db()
check(db().execute("SELECT sichtbarkeit FROM hb_importe WHERE id=?", (_iid,)).fetchone()[0] == portal.PRIVAT
      and db().execute("SELECT sichtbarkeit FROM hb_regeln WHERE suchbegriff='Juwelier Privat'").fetchone()[0]
      == portal.PRIVAT and not db().execute("SELECT 1 FROM hb_regeln WHERE sichtbarkeit IS NULL").fetchone(),
      "Update: Alte Importe und Regeln aus privaten Umsätzen werden privat")

# Zuordnung zum privaten Konto des anderen bleibt erhalten
sid = nr(post(p2, T2, "/e/vertraege/neu", vertrag(bezeichnung="Strom geteilt", konto_id=str(pk), beitrag="50")))
_s = c.get(f"/e/vertraege/{sid}/bearbeiten").get_data(as_text=True)
_sel = re.search(r'<select name="konto_id".*?</select>', _s, re.S).group(0)
_wahl = re.search(r'<option value="(\d*)" selected>([^<]*)', _sel)
check(_wahl and _wahl.group(1) == str(pk) and "privater Eintrag" in _wahl.group(2) and "Partnerkonto" not in _s,
      "Formular: private Zuordnung sichtbar, aber ohne Namen")
post(c, T, f"/e/vertraege/{sid}/bearbeiten", vertrag(bezeichnung="Strom geteilt", konto_id=_wahl.group(1), beitrag="51"))
_r = db().execute("SELECT konto_id, beitrag FROM vertraege WHERE id=?", (sid,)).fetchone()
check(tuple(_r) == (pk, "51.00"), "Speichern behält die private Zuordnung")
check(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="Raten", konto_id=str(pk))).status_code == 200,
      "Fremdes privates Konto nicht neu zuordenbar")

# Kosten: nur laufende Verträge
_alt = dict(status="aktiv", beitrag="100", zahlweise="monatlich", beginn="2020-01-01", laufzeit_monate=12,
            verlaengerung_monate=0)
check(portal.monatlich(_alt) == 0, "Abgelaufener Vertrag zählt nicht mehr")
check(portal.monatlich({**_alt, "verlaengerung_monate": 12}) == 100, "… mit Verlängerung schon")
check(portal.monatlich({**_alt, "beginn": portal.add_months(HEUTE, 2).isoformat()}) == 0, "Künftiger Vertrag zählt noch nicht")
check(portal.monatlich({**_alt, "beginn": HEUTE.isoformat()}) == 100, "Vertrag ab heute zählt")

# Monatsende bleibt Monatsende
_heute = portal.TODAY
tid = nr(post(c, T, "/e/termine/neu", dict(titel="Monatsletzter", datum="2027-01-31", wiederholung_monate="1",
                                           status="offen", sichtbarkeit="gemeinsam")))
_tage = []
for tag in (dt.date(2027, 1, 31), dt.date(2027, 2, 28), dt.date(2027, 3, 31)):
    portal.TODAY = lambda tag=tag: tag
    post(c, T, f"/e/termine/{tid}/erledigt", {})
    _tage.append(db().execute("SELECT datum FROM termine WHERE id=?", (tid,)).fetchone()[0])
check(_tage == ["2027-02-28", "2027-03-31", "2027-04-30"], f"Monatlicher Termin am 31. verrutscht nicht ({_tage})")
portal.TODAY = lambda: dt.date(2027, 6, 15)
_c = portal.contract_dates(dict(status="aktiv", beginn="2027-01-31", laufzeit_monate=1, verlaengerung_monate=1,
                                kuendigungsfrist_monate=0))
check(_c["ende"] == dt.date(2027, 6, 29), f"Vertrag vom 31.: Laufzeitende verrutscht nicht ({_c['ende']})")
portal.TODAY = _heute

# Sicherheit
_ziele = {"/e/vertraege": "/e/vertraege", "/kalender?tage=30": "/kalender?tage=30", "//evil.test": "",
          "/\\evil.test": "", "/\t/evil.test": "", "https://evil.test": "", "": "", None: ""}
check(all(portal.intern(a) == b for a, b in _ziele.items()), "Weiterleitung nur auf Seiten im Portal")
portal.FAILED.clear()
_c1 = portal.app.test_client()
_t = re.search(r'name="csrf" value="([^"]+)"', _c1.get("/login").get_data(as_text=True)).group(1)
_r = _c1.post("/login?next=/%09/evil.test", data=dict(username="partnerin2", password="partner12345", csrf=_t))
check(_r.status_code == 302 and "evil" not in _r.headers["Location"], "Login leitet nicht auf fremde Seiten")
_d = db()
_d.execute("UPDATE users SET totp_enabled=1, totp_secret=? WHERE username='partnerin2'",
           (portal.encrypt("JBSWY3DPEHPK3PXP"),))
_d.commit()
_versuche, _gesperrt = 0, False
while _versuche < 40 and not _gesperrt:
    _c1 = portal.app.test_client()
    _t = re.search(r'name="csrf" value="([^"]+)"', _c1.get("/login").get_data(as_text=True)).group(1)
    if _c1.post("/login", data=dict(username="partnerin2", password="partner12345", csrf=_t)).status_code == 429:
        _gesperrt = True
        break
    _t = re.search(r'name="csrf" value="([^"]+)"', _c1.get("/login/2fa").get_data(as_text=True)).group(1)
    for _ in range(3):
        _versuche += 1
        _gesperrt = _c1.post("/login/2fa", data=dict(code="abc", csrf=_t)).status_code == 429 or _gesperrt
check(_gesperrt and _versuche <= 10, f"2FA: Sperre greift trotz neuer Passworteingabe (nach {_versuche} Versuchen)")
portal.FAILED.clear()
_c1 = portal.app.test_client()
_t = re.search(r'name="csrf" value="([^"]+)"', _c1.get("/login").get_data(as_text=True)).group(1)
_c1.post("/login", data=dict(username="partnerin2", password="partner12345", csrf=_t))
_t = re.search(r'name="csrf" value="([^"]+)"', _c1.get("/login/2fa").get_data(as_text=True)).group(1)
_code = portal._hotp("JBSWY3DPEHPK3PXP", int(portal.time.time() // 30))
check(_c1.post("/login/2fa", data=dict(code=_code, csrf=_t)).status_code == 302
      and _c1.get("/").status_code == 200 and not portal.FAILED, "2FA: richtiger Code meldet weiter an")
_f = {"=1+1": "'=1+1", "@x": "'@x", "-2+3+cmd|' /C calc'!A0": "'-2+3+cmd|' /C calc'!A0", "+49 0": "+49 0",
      "-5,00": "-5,00", "Strom": "Strom"}
check(all(portal.csv_text(a) == b for a, b in _f.items()), "CSV: Formeln entschärft, Telefonnummern unverändert")
nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="=1+1")))
_s = c.get("/export/vertraege.csv").get_data(as_text=True)
check(";'=1+1;" in _s and ";=1+1;" not in _s, "CSV-Export: keine Formel aus Texten")
c.post("/import/vertraege", data=dict(csrf=T, datei=(io.BytesIO("Bezeichnung\n'=2+2\n".encode()), "v.csv")),
       content_type="multipart/form-data")
check(db().execute("SELECT 1 FROM vertraege WHERE bezeichnung='=2+2'").fetchone() is not None,
      "CSV-Import: Schutzzeichen wieder entfernt")

print("Neu in 1.13: Backup, Mail-Wiederholung, gleichzeitiges Bearbeiten")
portal.FAILED.clear()
_d = db()
_d.execute("UPDATE users SET totp_enabled=0 WHERE username='partnerin2'")
_d.commit()
p2, T2 = login("partnerin2", "partner12345")
wartung = portal.wartung


def einst(**kw):
    d = db()
    for k, v in kw.items():
        d.execute("INSERT OR REPLACE INTO portal_settings (key, value) VALUES (?, ?)", (k, v))
    d.commit()


def wert(k):
    r = db().execute("SELECT value FROM portal_settings WHERE key=?", (k,)).fetchone()
    return r[0] if r else ""


einst(backup_uhrzeit="00:00")
check(wartung.backup_faellig() and len(wartung.liste()) == 1, "Automatisches Backup läuft, wenn es fällig ist")
check(not wartung.backup_faellig(), "… nur einmal am Tag")
_name = wartung.liste()[0]["datei"]
_r = c.get(f"/backup/auto/{_name}")
_z = zipfile.ZipFile(io.BytesIO(_r.data))
check({"haushalt.db", "encryption.key", "LIESMICH.txt"} <= set(_z.namelist()), "Automatisches Backup ist vollständig")
check(p2.get(f"/backup/auto/{_name}").status_code == 403 and post(p2, T2, "/backup/automatik", {}).status_code == 403,
      "Backups nur für Admins")
check(c.get("/backup/auto/..%2Fhaushalt.db").status_code == 404, "Nur echte Backups abrufbar")
check(post(c, T, "/backup/automatik", dict(aktion="jetzt")).status_code == 302 and _name[:15] in c.get(
    "/backup").get_data(as_text=True), "„Jetzt sichern“ und Backup-Seite")
_ext = os.environ["BACKUP_DIR"]
for d in ([HEUTE - dt.timedelta(days=i) for i in range(1, 100)]):
    open(os.path.join(_ext, f"auto_{d:%Y-%m-%d}_030000.zip"), "wb").close()
wartung._aufraeumen(_ext, 14)
_rest = [b["datei"] for b in wartung.liste()]
_erste = {min(f"auto_{HEUTE - dt.timedelta(days=i):%Y-%m-%d}_030000.zip" for i in range(1, 100)
              if f"{HEUTE - dt.timedelta(days=i):%Y-%m}" == mon) for mon in
          {f"{HEUTE - dt.timedelta(days=i):%Y-%m}" for i in range(1, 100)}}
check(14 <= len(_rest) <= 14 + 6 and _erste <= set(_rest), f"Aufräumen: letzte 14 und Monatsstände bleiben ({len(_rest)})")
_alt_dir = os.environ["BACKUP_DIR"]
os.environ["BACKUP_DIR"] = os.path.join(DATA, "haushalt.db", "geht-nicht")
einst(backup_letzter="", backup_versuch="")
check(wartung.backup_faellig() and wert("backup_fehler") and "Backup klappt gerade nicht" in c.get("/").get_data(
    as_text=True), "Backup-Fehler steht beim Admin auf der Startseite")
check("Backup klappt" not in p2.get("/").get_data(as_text=True), "… bei anderen nicht")
check(not wartung.backup_faellig(), "… nächster Versuch erst nach einer Stunde")
os.environ["BACKUP_DIR"] = _alt_dir
einst(backup_versuch="2000-01-01T00:00:00")
check(wartung.backup_faellig() and not wert("backup_fehler"), "… und dann klappt es wieder")
_name = wartung.liste()[0]["datei"]

einst(mail_server="127.0.0.1", mail_port="1", mail_absender="portal@example.com", mail_uhrzeit="00:00",
      mail_werktags="0", mail_letzter_lauf="", mail_versuch="", mail_fehler="")
_d = db()
_d.execute("UPDATE users SET email='t@example.com', benachrichtigung=? WHERE username='admin'",
           (json.dumps(dict(kategorien=["termine"], vorlauf=30)),))
_d.commit()
post(c, T, "/e/termine/neu", dict(titel="Mailtest", datum=HEUTE.isoformat(), status="offen", sichtbarkeit="gemeinsam"))


def _kaputt(*_a, **_k):
    raise OSError("Connection refused")


_echt, mail_modul.senden = mail_modul.senden, _kaputt
check(mail_modul._faellig_pruefen() and wert("mail_fehler"), "Mailserver nicht erreichbar: Fehler gemerkt")
check("Erinnerungsmails kommen gerade nicht an" in c.get("/").get_data(as_text=True)
      and "Connection" not in p2.get("/").get_data(as_text=True), "Mail-Fehler steht auf der Startseite")
check(not mail_modul._faellig_pruefen(), "Mail: nicht sofort noch einmal")
_gesendet = []
mail_modul.senden = lambda cfg, an, *a, **k: _gesendet.append(an)
einst(mail_versuch="2000-01-01T00:00:00")
check(mail_modul._faellig_pruefen() and _gesendet.count("t@example.com") == 1 and not wert("mail_fehler"),
      f"Mail: neuer Versuch am selben Tag klappt ({_gesendet})")
einst(mail_versuch="2000-01-01T00:00:00")
_anzahl = len(_gesendet)
mail_modul._faellig_pruefen()
check(len(_gesendet) == _anzahl, "Mail: nichts doppelt verschickt")
mail_modul.senden = _echt


def stand(client, url):
    return re.search(r'name="stand" value="([^"]+)"', client.get(url).get_data(as_text=True)).group(1)


gid = nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="Gleichzeitig", beitrag="50")))
_u = f"/e/vertraege/{gid}/bearbeiten"
_s1, _s2 = stand(c, _u), stand(p2, _u)
post(c, T, _u, vertrag(bezeichnung="Gleichzeitig", beitrag="60", stand=_s1))
_r = post(p2, T2, _u, vertrag(bezeichnung="Gleichzeitig", beitrag="50", notiz="x", stand=_s2))
_s = _r.get_data(as_text=True)
check(_r.status_code == 200 and "während du ihn bearbeitet hast" in _s and "60,00 €" in _s
      and db().execute("SELECT beitrag FROM vertraege WHERE id=?", (gid,)).fetchone()[0] == "60.00",
      "Gleichzeitig bearbeitet: Warnung statt Überschreiben")
_s3 = re.search(r'name="stand" value="([^"]+)"', _s).group(1)
check(post(p2, T2, _u, vertrag(bezeichnung="Gleichzeitig", beitrag="60", notiz="x", stand=_s3)).status_code == 302,
      "… zweites Speichern geht")
_s4 = stand(c, _u)
post(p2, T2, _u, vertrag(bezeichnung="Gleichzeitig", beitrag="61", stand=stand(p2, _u)))
_r = post(c, T, _u, vertrag(bezeichnung="", beitrag="62", stand=_s4)).get_data(as_text=True)
check(re.search(r'name="stand" value="([^"]+)"', _r).group(1) == _s4, "… auch nach einem Eingabefehler dazwischen")

print("Neu in 1.13: Beitragsverlauf, Kündigungsschreiben, Papierkorb, App-Symbol")
vid = nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="Verlauf", beitrag="40", beginn="2024-01-01",
                                               laufzeit_monate="12", verlaengerung_monate="12",
                                               kuendigungsfrist_monate="1", vertragsnummer="V-77", person_id="1")))
_u = f"/e/vertraege/{vid}/bearbeiten"
_basis = dict(bezeichnung="Verlauf", beginn="2024-01-01", laufzeit_monate="12", verlaengerung_monate="12",
              kuendigungsfrist_monate="1", vertragsnummer="V-77", person_id="1")


def verlauf():
    return [tuple(r) for r in db().execute("SELECT gueltig_ab, beitrag FROM beitragsverlauf WHERE vertrag_id=? "
                                           "ORDER BY gueltig_ab", (vid,))]


post(c, T, _u, vertrag(**_basis, beitrag="40", notiz="nur Notiz"))
check(verlauf() == [], "Beitragsverlauf: ohne Änderung kein Eintrag")
post(c, T, _u, vertrag(**_basis, beitrag="500"))
post(c, T, _u, vertrag(**_basis, beitrag="50"))
check(verlauf() == [("2024-01-01", "40.00"), (HEUTE.isoformat(), "50.00")], f"Beitrag geändert: alt und neu ({verlauf()})")
_s = c.get(f"/e/vertraege/{vid}").get_data(as_text=True)
check("+10,00 € pro Monat" in _s and "+25,0 %" in _s, "Verlauf zeigt die Erhöhung")
post(c, T, f"/vertrag/{vid}/beitrag", dict(ab="2025-01-01", beitrag="540", zahlweise="jährlich"))
_s = c.get(f"/e/vertraege/{vid}").get_data(as_text=True)
check(len(verlauf()) == 3 and "45,00 €" in _s, "Früheren Beitrag nachtragen, auf den Monat umgerechnet")
post(c, T, f"/vertrag/{vid}/beitrag", dict(ab=(HEUTE + dt.timedelta(days=5)).isoformat(), beitrag="9", zahlweise="monatlich"))
check(len(verlauf()) == 3, "Beitrag in der Zukunft abgelehnt")
post(c, T, _u, vertrag(**_basis, beitrag="45"))
post(c, T, _u, vertrag(**_basis, beitrag="50"))

_u = f"/vertrag/{vid}/kuendigung"
_ende = portal.fmt_date(portal.contract_dates(dict(db().execute("SELECT * FROM vertraege WHERE id=?",
                                                               (vid,)).fetchone()))["ende"])
_s = c.get(_u).get_data(as_text=True)
check(f"fristgerecht zum {_ende}" in _s and "V-77" in _s, "Kündigungsschreiben mit Datum und Vertragsnummer")
_brief = dict(name="Max Mustermann", absender="Musterstraße 1\n12345 Musterstadt", empfaenger="Muster AG",
              empfaenger_adresse="Beispielweg 2\n12345 Musterstadt", datum=HEUTE.isoformat(), zum="2027-12-31", merken="1")
_s = post(c, T, _u, {**_brief, "art": "sonder", "grund": "Beitragserhöhung <b>"}).get_data(as_text=True)
check("außerordentlich zum 31.12.2027" in _s and "Beitragserhöhung &lt;b&gt;" in _s, "Außerordentliche Kündigung mit Grund")
check(db().execute("SELECT anbieter_adresse FROM vertraege WHERE id=?", (vid,)).fetchone()[0].startswith("Beispielweg")
      and db().execute("SELECT adresse FROM personen WHERE id=1").fetchone()[0].startswith("Musterstraße"),
      "Adressen werden gemerkt")
post(c, T, _u, {**_brief, "art": "frist", "aktion": "eintragen"})
check(tuple(db().execute("SELECT status, gekuendigt_zum FROM vertraege WHERE id=?", (vid,)).fetchone())
      == ("gekündigt", "2027-12-31"), "Als gekündigt eintragen")
_pv = nr(post(p2, T2, "/e/vertraege/neu", vertrag(bezeichnung="Privatvertrag", sichtbarkeit=portal.PRIVAT, beitrag="10")))
check(c.get(f"/vertrag/{_pv}/kuendigung").status_code == 403
      and post(c, T, f"/vertrag/{_pv}/beitrag", dict(ab="2025-01-01", beitrag="1", zahlweise="monatlich")).status_code
      == 403, "Kündigung und Verlauf fremder privater Verträge gesperrt")

# Papierkorb: Vertrag mit Verlauf und verknüpftem Termin; Fahrzeug mit Tankbuch und Foto
tid = nr(post(c, T, "/e/termine/neu", dict(titel="Zum Vertrag", datum=HEUTE.isoformat(), status="offen",
                                          sichtbarkeit="gemeinsam", vertrag_id=str(vid))))
_vorher = dict(db().execute("SELECT * FROM vertraege WHERE id=?", (vid,)).fetchone())
_v3 = verlauf()
post(c, T, f"/e/vertraege/{vid}/loeschen", {})
check(not db().execute("SELECT 1 FROM vertraege WHERE id=?", (vid,)).fetchone() and not verlauf()
      and "Verlauf" in c.get("/papierkorb").get_data(as_text=True), "Gelöschter Vertrag liegt im Papierkorb")
_pid = db().execute("SELECT MAX(id) FROM papierkorb").fetchone()[0]
post(c, T, f"/papierkorb/{_pid}/wiederherstellen", {})
check(dict(db().execute("SELECT * FROM vertraege WHERE id=?", (vid,)).fetchone()) == _vorher and verlauf() == _v3
      and db().execute("SELECT vertrag_id FROM termine WHERE id=?", (tid,)).fetchone()[0] == vid
      and not db().execute("SELECT 1 FROM papierkorb WHERE id=?", (_pid,)).fetchone(),
      "Wiederhergestellt: Vertrag, Verlauf und Termin-Zuordnung")
from PIL import Image as _Image  # noqa: E402
fid = nr(post(c, T, "/e/fahrzeuge/neu", dict(bezeichnung="Korbauto", status="aktiv", sichtbarkeit="gemeinsam",
                                            kennzeichen="AB-XY 9")))
_kind, _spalte = portal.CASCADE["fahrzeuge"][0]
_d = db()
_d.execute(f"INSERT INTO {_kind} ({_spalte}, sichtbarkeit, created) VALUES (?, 'gemeinsam', 'x')", (fid,))
_d.commit()
_b = io.BytesIO()
_Image.new("RGB", (40, 30), "navy").save(_b, "JPEG")
c.post(f"/e/fahrzeuge/{fid}/bilder", data=dict(csrf=T, fotos=(io.BytesIO(_b.getvalue()), "a.jpg")),
       content_type="multipart/form-data")
_datei = db().execute("SELECT datei FROM bilder WHERE entity='fahrzeuge' AND entity_id=?", (fid,)).fetchone()[0]
post(c, T, f"/e/fahrzeuge/{fid}/loeschen", {})
_neu = nr(post(c, T, "/e/fahrzeuge/neu", dict(bezeichnung="Nachfolger", status="aktiv", sichtbarkeit="gemeinsam")))
_pid = db().execute("SELECT MAX(id) FROM papierkorb").fetchone()[0]
_ziel = nr(post(c, T, f"/papierkorb/{_pid}/wiederherstellen", {}))
_bid = db().execute("SELECT id FROM bilder WHERE entity='fahrzeuge' AND entity_id=?", (_ziel,)).fetchone()[0]
check(_neu == fid and _ziel != fid and db().execute("SELECT bezeichnung FROM fahrzeuge WHERE id=?", (_neu,)).fetchone()[0]
      == "Nachfolger" and db().execute(f"SELECT COUNT(*) FROM {_kind} WHERE {_spalte}=?", (_ziel,)).fetchone()[0] == 1
      and c.get(f"/bild/{_bid}/gross").status_code == 200, "Alte Nummer schon vergeben: Tankbuch und Foto ziehen mit um")
post(p2, T2, f"/e/vertraege/{_pv}/loeschen", {})
_pid = db().execute("SELECT MAX(id) FROM papierkorb").fetchone()[0]
check("Privatvertrag" not in c.get("/papierkorb").get_data(as_text=True)
      and post(c, T, f"/papierkorb/{_pid}/wiederherstellen", {}).status_code == 404
      and "Privatvertrag" in p2.get("/papierkorb").get_data(as_text=True), "Papierkorb: Privates sieht nur der Besitzer")
post(p2, T2, f"/papierkorb/{_pid}/endgueltig", {})
check("Privatvertrag" not in c.get("/protokoll").get_data(as_text=True), "… und steht nicht im Protokoll")
post(c, T, f"/e/fahrzeuge/{_ziel}/loeschen", {})
check(os.path.exists(os.path.join(portal.BILD_DIR, _datei)), "Fotos bleiben, solange der Eintrag im Papierkorb liegt")
_d = db()
_d.execute("UPDATE papierkorb SET geloescht='2020-01-01T00:00:00' WHERE titel LIKE 'Korbauto%'")
_d.commit()
check(wartung.papierkorb_leeren() == 1 and not os.path.exists(os.path.join(portal.BILD_DIR, _datei))
      and wartung.papierkorb_leeren() == 0, "Nach 30 Tagen endgültig weg, auch die Fotos")

_m = portal.app.test_client().get("/manifest.webmanifest")
_j = json.loads(_m.data)
check(_j["display"] == "standalone" and all(c.get(i["src"]).status_code == 200 for i in _j["icons"])
      and "apple-touch-icon" in c.get("/").get_data(as_text=True), "App-Symbol für den Home-Bildschirm")

_r = post(c, T, "/backup/wiederherstellen", dict(auto=_name, bestaetigung="wiederherstellen"))
c, T = login("admin", "admin12345")
check(_r.headers["Location"].endswith("/login") and os.path.exists(os.path.join(_ext, _name))
      and not db().execute("SELECT 1 FROM vertraege WHERE bezeichnung='Verlauf'").fetchone(),
      "Automatisches Backup direkt eingespielt, Datei bleibt erhalten")

print("Neu in 1.13.1: Benutzer-Nummern, private Paperless-Dokumente, Sicherung vor dem Update")
_rechte = {f"r_{m}": "bearbeiten" for m in portal.MODULES}


def benutzer(name):
    post(c, T, "/benutzer", dict(username=name, password="partner12345", **_rechte))
    return db().execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()[0]


_alt = benutzer("alt")
pa, Ta = login("alt", "partner12345")
nr(post(pa, Ta, "/e/vertraege/neu", vertrag(bezeichnung="Altgeheim", sichtbarkeit=portal.PRIVAT, beitrag="10")))
with portal.app.test_request_context():
    _link = f"/kalender/{_alt}.ics?token={portal.user_ics_token(_alt)}"
check(pa.get(_link).status_code == 200, "Kalender-Link des Benutzers geht")
post(c, T, f"/benutzer/{_alt}/loeschen", {})
_neu = benutzer("neu")
pn, Tn = login("neu", "partner12345")
check(_neu > _alt and "Altgeheim" not in pn.get("/e/vertraege").get_data(as_text=True)
      and pn.get(_link).status_code == 404, "Neuer Benutzer erbt weder Privates noch Kalender-Link eines gelöschten")
_d = db()  # Bestand aus 1.13.0: Zähler fehlt noch
_d.execute("DELETE FROM users WHERE id=?", (_neu,))
_d.execute("DELETE FROM portal_settings WHERE key='benutzer_nr'")
_d.commit()
portal.init_db()
check(benutzer("neu") > _alt, "… auch wenn der Benutzer schon vor diesem Update gelöscht wurde")
pn, Tn = login("neu", "partner12345")

_orig = (portal.paperless_request, portal.paperless_correspondents, portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN)
portal.paperless_request = lambda pfad, params=None, **kw: {"results": list(_docs)} if pfad.endswith("documents/") \
    else next(x for x in _docs if f"/{x['id']}/" in pfad)
portal.paperless_correspondents = lambda: {}
portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN = "http://paperless.test", "x"
portal.app.jinja_env.globals["PAPERLESS_API"] = True
_d = db()
_d.execute("DELETE FROM belege WHERE paperless_id IN (1, 2, 3)")
_d.execute("DELETE FROM papierkorb")
_d.commit()
_priv = nr(post(pn, Tn, "/e/vertraege/neu", vertrag(bezeichnung="Privat mit Dokument", sichtbarkeit=portal.PRIVAT)))
_gem = nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="Gemeinsam", sichtbarkeit="gemeinsam")))
post(pn, Tn, f"/e/vertraege/{_priv}/belege", dict(paperless_id="2"))


def treffer(client):
    s = client.get(f"/e/vertraege/{_gem}?pl_q=Rechnung").get_data(as_text=True)
    return [x["id"] for x in _docs if x["title"] in s]


def verknuepft(client, token, doc):
    post(client, token, f"/e/vertraege/{_gem}/belege", dict(paperless_id=str(doc)))
    return bool(db().execute("SELECT 1 FROM belege WHERE entity_id=? AND paperless_id=?", (_gem, doc)).fetchone())


check(treffer(c) == [1, 3] and treffer(pn) == [1, 2, 3], "Paperless-Suche blendet Dokumente fremder privater Einträge aus")
check(not verknuepft(c, T, 2), "… und sie lassen sich nicht per Nummer verknüpfen")
post(pn, Tn, f"/e/vertraege/{_priv}/loeschen", {})
check(treffer(c) == [1, 3] and not verknuepft(c, T, 2), "… auch nicht, wenn der Eintrag im Papierkorb liegt")
check(verknuepft(pn, Tn, 2) and "Rechnung neu" in c.get(f"/e/vertraege/{_gem}").get_data(as_text=True),
      "Der Besitzer kann das Dokument selbst freigeben")
_eink = nr(post(c, T, "/e/einkommen/neu", dict(arbeitgeber="Muster GmbH", person_id="1", art="Vollzeit", status="aktiv",
                                              sichtbarkeit="gemeinsam")))
post(c, T, f"/e/einkommen/{_eink}/belege", dict(paperless_id="3"))
_d = db()
_d.execute("UPDATE users SET rechte=? WHERE username='neu'", (json.dumps(dict(vertraege="bearbeiten")),))
_d.commit()
check(3 not in treffer(pn) and 3 in treffer(c), "Ohne Recht für Einkommen: dessen Dokumente bleiben verborgen")
portal.paperless_request, portal.paperless_correspondents, portal.PAPERLESS_URL, portal.PAPERLESS_TOKEN = _orig
portal.app.jinja_env.globals["PAPERLESS_API"] = False

wartung.vor_update(portal)
check(not os.path.exists(wartung._update_kopie()), "Gleiche Version: keine Sicherung beim Start")
einst(app_version="1.13.0", backup_auto="0")
_nr = int(wert("benutzer_nr"))
wartung.vor_update(portal)
portal.init_db()
check(os.path.exists(wartung._update_kopie()) and wert("app_version") == portal.APP_VERSION,
      "Neue Version: Datenbank vor dem Umbau kopiert")
post(c, T, "/e/personen/neu", {"vorname": "NachDemUpdate"})
os.environ["BACKUP_DIR"] = os.path.join(DATA, "haushalt.db", "geht-nicht")
check(not wartung.update_backup() and os.path.exists(wartung._update_kopie())
      and "Backup klappt gerade nicht" in c.get("/").get_data(as_text=True), "… Fehler wird gemeldet, Kopie bleibt")
os.environ["BACKUP_DIR"] = _alt_dir
einst(backup_versuch="")
check(wartung.update_backup() and not os.path.exists(wartung._update_kopie()) and not wert("backup_fehler"),
      "… neuer Versuch klappt")
_vu = next((b["datei"] for b in wartung.liste() if "_vor_update" in b["datei"]), "")
check(_vu and "(vor dem Update)" in c.get("/backup").get_data(as_text=True)
      and c.get(f"/backup/auto/{_vu}").status_code == 200, "Backup-Seite zeigt den Stand vor dem Update")
benutzer("spaeter")
post(c, T, "/backup/wiederherstellen", dict(auto=_vu, bestaetigung="wiederherstellen"))
c, T = login("admin", "admin12345")
check(T and not db().execute("SELECT 1 FROM personen WHERE vorname='NachDemUpdate'").fetchone()
      and db().execute("SELECT 1 FROM bilder").fetchone() is not None, "Stand vor dem Update lässt sich einspielen")
check(int(wert("benutzer_nr")) == _nr + 1, "Benutzer-Nummern bleiben auch nach dem Einspielen verbraucht")

# Oberfläche: Liniensymbole und Fristenliste
import symbole  # noqa: E402
_svg = open(os.path.join(os.path.dirname(symbole.__file__), "static", "symbole.svg"), encoding="utf-8").read()
check(all(f'id="{n}"' in _svg for n in symbole.SYMBOLE.values()), "Zu jedem Symbol gibt es ein Bild")
check(all(e["icon"].rstrip("\ufe0f") in symbole.SYMBOLE for e in portal.ALL_ENTITIES.values()),
      "Alle Bereiche im Menü haben ein Symbol")
_heute = portal.TODAY()
for _tage, _titel in ((-3, "FristAlt"), (5, "FristNah"), (40, "FristFern")):
    post(c, T, "/e/termine/neu", {"titel": _titel, "datum": (_heute + dt.timedelta(days=_tage)).isoformat(),
                                  "status": "offen"})
_kal = c.get("/kalender?tage=90").get_data(as_text=True)
_zeile = {t: next((z for z in _kal.split('<li class="frist ')[1:] if t in z), "") for t in ("FristAlt", "FristNah", "FristFern")}
check(_zeile["FristAlt"].startswith("danger") and "überfällig seit 3 Tagen" in _zeile["FristAlt"], "Kalender: Überfälliges rot")
check(_zeile["FristNah"].startswith("warn") and "in 5 Tagen" in _zeile["FristNah"]
      and _zeile["FristFern"].startswith('"'), "… nur nahe Fristen hervorgehoben")
_fern = _heute + dt.timedelta(days=40)
check(f"{portal.haushaltsbuch.MONATE[_fern.month - 1]} {_fern.year}" in _kal, "… Monate ausgeschrieben")
check(all(" style=" not in c.get(u).get_data(as_text=True) for u in ("/", "/kalender", "/e/vertraege", "/kfz")),
      "Keine Formatangaben direkt in den Seiten")

print("Neu in 1.14.1: Rechte bei Summen, Abmelden, 2FA mit Passwort, Kalender-Link, Uploads")
portal.FAILED.clear()
_pid = nr(post(c, T, "/e/personen/neu", dict(vorname="Rechtetest", adresse="Geheimweg 7")))
_kid = nr(post(c, T, "/e/konten/neu", dict(bezeichnung="KontoRechte", person_id=_pid, status="aktiv")))
nr(post(c, T, "/e/einkommen/neu", dict(bezeichnung="JobRechte", arbeitgeber="FirmaRechte", person_id=_pid, konto_id=_kid,
                                      netto_monat="4321", gehaelter="12", status="aktiv")))
_vid = nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="VertragRechte", person_id=_pid, konto_id=_kid, beitrag="77,77")))


def mit_recht(name, **rechte):
    post(c, T, "/benutzer", dict(username=name, password="partner12345", **{f"r_{k}": v for k, v in rechte.items()}))
    return login(name, "partner12345")


def seite(client, url):
    return client.get(url).get_data(as_text=True)


_s = seite(mit_recht("nurhaushalt", core="lesen")[0], "/e/personen")
check("Rechtetest" in _s and not any(x in _s for x in ("4.321", "KontoRechte", "VertragRechte")),
      "Nur „Haushalt“: keine Einnahmen, Konten und Verträge bei den Personen")
_k = mit_recht("nurkonten", konten="lesen")[0]
_s = seite(_k, "/e/konten") + seite(_k, f"/e/konten/{_kid}")
check("KontoRechte" in _s and not any(x in _s for x in ("4.321", "77,77", "FirmaRechte", "VertragRechte")),
      "Nur „Konten“: weder Gehalt noch Abbuchungen beim Konto")
_s = seite(c, "/e/personen") + seite(c, f"/e/konten/{_kid}")
check(all(x in _s for x in ("4.321", "77,77", "VertragRechte")), "… mit allen Rechten sind sie da")
_v, _TV = mit_recht("nurvertraege", vertraege="bearbeiten")
check("Geheimweg" not in seite(_v, f"/vertrag/{_vid}/kuendigung")
      and "Geheimweg" in seite(c, f"/vertrag/{_vid}/kuendigung"), "Kündigung: Adresse nur mit Recht für „Haushalt“")
_fz = nr(post(c, T, "/e/fahrzeuge/neu", dict(bezeichnung="AutoRechte", status="aktiv")))
_d = db()
_d.execute("UPDATE vertraege SET fahrzeug_id=? WHERE id=?", (_fz, _vid))
_d.commit()
check(_v.get("/e/vertraege").status_code == 200 and _v.get("/").status_code == 200,
      "Vertrag zu einem Fahrzeug ohne KFZ-Recht: Seiten gehen weiter")
for _m in portal.PERM_MODULES:
    _x = mit_recht(f"nur-{_m}", **{_m: "lesen"})[0]
    _st = [(u, _x.get(u).status_code) for u in ["/", "/kalender", "/suche?q=Rechte", "/notfallordner", "/versicherungen",
                                               "/immobilien", "/kfz", "/rechnungen", "/altersvorsorge", "/haushaltsbuch"]
           + [f"/e/{e}" for e in portal.ENTITIES]]
    check(all(s in (200, 403) for _u, s in _st), f"Nur Recht „{_m}“: keine Seite stürzt ab "
          f"{[x for x in _st if x[1] not in (200, 403)] or ''}")

# Abmelden beendet auch eine kopierte Anmeldung, andere Geräte bleiben angemeldet
_a, _Ta = login("nurkonten", "partner12345")
_kopie = portal.app.test_client()
_kopie.set_cookie("session", _a.get_cookie("session").value)
check(_kopie.get("/konto").status_code == 200, "Kopierte Anmeldung gilt vor dem Abmelden")
post(_a, _Ta, "/logout", {})
check(_kopie.get("/konto").status_code == 302, "… und nach dem Abmelden nicht mehr")
check(_k.get("/konto").status_code == 200, "… das andere Gerät bleibt angemeldet")


# Zwei-Faktor-Anmeldung nur mit Passwort einrichten oder ersetzen
def geheim(name):
    return db().execute("SELECT totp_secret FROM users WHERE username=?", (name,)).fetchone()[0]


def einrichten(pw):
    post(_v, _TV, "/konto/2fa/start", dict(password=pw))
    with _v.session_transaction() as s_:
        neu = s_.get("totp_neu")
    if neu:
        post(_v, _TV, "/konto/2fa/bestaetigen", dict(code=portal._hotp(neu, int(portal.time.time() // 30))))


einrichten("falsch")
check(not geheim("nurvertraege"), "2FA: Einrichten nur mit richtigem Passwort")
einrichten("partner12345")
_erst = geheim("nurvertraege")
check(_erst and "Neues Handy einrichten" in seite(_v, "/konto"), "… mit Passwort klappt es")
einrichten("falsch")
check(geheim("nurvertraege") == _erst, "2FA: Handy wechseln nicht ohne Passwort")
einrichten("partner12345")
check(geheim("nurvertraege") != _erst, "… mit Passwort schon")
_admin = db().execute("SELECT id, password FROM users WHERE username='admin'").fetchone()
post(c, T, f"/benutzer/{_admin[0]}/passwort", dict(password="ohnealtes123"))
check(db().execute("SELECT password FROM users WHERE id=?", (_admin[0],)).fetchone()[0] == _admin[1],
      "Eigenes Passwort lässt sich nicht über die Benutzerliste ohne das alte ändern")
_d = db()
_d.execute("UPDATE users SET totp_enabled=1, totp_secret=? WHERE username='nurkonten'", (portal.encrypt("JBSWY3DPEHPK3PXP"),))
_d.commit()
portal.REQUIRE_2FA = True
check("/login" in _k.get("/").headers["Location"], "2FA Pflicht: auf anderem Gerät eingerichtet heißt neu anmelden")
portal.REQUIRE_2FA = False

# Kalender-Link einzeln erneuern
_links = [re.search(r"/kalender/\d+\.ics\?token=[0-9a-f]+", seite(x, "/kalender")).group(0) for x in (c, _v)]
post(_v, _TV, "/kalender/neuer-link", {})
_neu = re.search(r"/kalender/\d+\.ics\?token=[0-9a-f]+", seite(_v, "/kalender")).group(0)
_anon = portal.app.test_client()
check([_anon.get(u).status_code for u in (_links[1], _neu, _links[0])] == [403, 200, 200],
      "Kalender-Link: alter ungültig, neuer geht, andere Benutzer unberührt")

# Große Uploads nur nach der Anmeldung


class Strom(io.BytesIO):
    def close(self):  # offen lassen, um danach zu zählen
        pass


def hochladen(client, url, csrf=""):
    inhalt = (f'--g\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{csrf}\r\n--g\r\nContent-Disposition: form-data; '
              'name="datei"; filename="a.zip"\r\n\r\n').encode() + b"x" * 3_000_000 + b"\r\n--g--\r\n"
    strom = Strom(inhalt)
    r = client.post(url, input_stream=strom, content_length=len(inhalt),
                    content_type="multipart/form-data; boundary=g")
    return r.status_code, strom.tell()  # so viel hat das Portal angenommen


_erg = [hochladen(portal.app.test_client(), "/backup/wiederherstellen"), hochladen(_v, "/backup/wiederherstellen", _TV),
        hochladen(portal.app.test_client(), "/login")]
check([s for s, _ in _erg] == [302, 403, 413] and all(n < 300_000 for _, n in _erg),
      f"Große Dateien ohne Anmeldung bzw. Recht werden nicht angenommen ({_erg})")
_erg = hochladen(c, "/backup/wiederherstellen", T)
check(_erg[0] == 302 and _erg[1] > 2_900_000, f"… vom Administrator schon ({_erg})")


# Paperless: nur PDF und Bilder direkt anzeigen
class Antwort(io.BytesIO):
    headers = {}


def pl_datei(typ, url="datei"):
    a = Antwort(b"<script>1</script>")
    a.headers = {"Content-Type": typ, "Content-Disposition": 'attachment; filename="a.x"'}
    portal.paperless_request = lambda *_a, **_k: a
    return c.get(f"/paperless/5/{url}")


_orig = portal.paperless_request, portal._check_linked
portal._check_linked = lambda _i: None
_r = pl_datei("text/html; charset=utf-8")
check(_r.headers["Content-Disposition"].startswith("attachment") and "html" not in _r.headers["Content-Type"]
      and "script-src 'self'" in _r.headers["Content-Security-Policy"], "Paperless: Webseiten nur als Download")
check(pl_datei("image/svg+xml").headers["Content-Disposition"].startswith("attachment"), "… ebenso SVG")
_r = pl_datei("application/pdf")
check(_r.headers["Content-Disposition"] == 'inline; filename="a.x"' and _r.headers["Content-Type"] == "application/pdf",
      "… PDF weiter direkt im Browser")
check(b"<script>" not in pl_datei("text/html", "vorschau").data, "… Vorschau nur als Bild")
portal.paperless_request, portal._check_linked = _orig

print("Neu in 1.14.2: Adresse des Reverse-Proxys")
from flask import Flask as _Flask, request as _request  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix as _ProxyFix  # noqa: E402

_a = _Flask("probe")
_a.add_url_rule("/", "x", lambda: f"{_request.remote_addr} {_request.scheme}")
_a.wsgi_app = portal.NurVomProxy(_a.wsgi_app, _ProxyFix(_a.wsgi_app, x_for=1, x_proto=1, x_host=1),
                                 portal.proxy_netze("127.0.0.1, 2001:db8:1::/64, quatsch"))


def _von(ip):
    return _a.test_client().get("/", headers={"X-Forwarded-For": "2001:db8:5::99", "X-Forwarded-Proto": "https"},
                                environ_base={"REMOTE_ADDR": ip}).get_data(as_text=True)


check(_von("127.0.0.1") == "2001:db8:5::99 https" and _von("2001:db8:1::5") == "2001:db8:5::99 https"
      and _von("::ffff:127.0.0.1") == "2001:db8:5::99 https", "Vom Proxy: echte Adresse und HTTPS übernommen")
check(_von("2001:db8:2::8") == "2001:db8:2::8 http" and _von("2001:db8:9::9") == "2001:db8:9::9 http",
      "Direkter Aufruf: erfundene Adresse wird ignoriert")

print("Neu in 1.15: Notfallordner jährlich prüfen, Handy-Ansicht")
_nf = "Notfallordner prüfen und neu drucken"
c.post("/notfallordner/geprueft", data=dict(csrf="falsch"))
check(not db().execute("SELECT 1 FROM portal_settings WHERE key='notfall_geprueft'").fetchone(), "Bestätigen nur mit Formular-Token")
_s = seite(c, "/kalender?tage=60")
check(_nf in _s and 'href="/notfallordner"' in _s, "Kalender: Erinnerung führt zum Notfallordner")
einst(notfall_start=(HEUTE - dt.timedelta(days=40)).isoformat(), portal_url="https://haushalt.example.com")
check("Jetzt wieder fällig" in seite(c, "/notfallordner") and _nf in seite(c, "/"), "Fällig: Hinweis auf Seite und Übersicht")
_lk = re.search(r"/kalender/\d+\.ics\?token=[0-9a-f]+", seite(c, "/kalender")).group(0)
check("URL:https://haushalt.example.com/notfallordner" in seite(c, _lk), "… auch im Kalender-Abo mit richtigem Link")
_zeile = db().execute("SELECT * FROM users WHERE username='admin'").fetchone()
_fr = mail_modul.fristen_fuer(_zeile, dict(kategorien=["notfall"], vorlauf=30))
check([x["titel"] for x in _fr] == [_nf], "… und als eigene Auswahl für Mails")
_txt = mail_modul._mail_inhalt(dict(mail_modul.DEFAULTS, portal_url="https://haushalt.example.com"), _zeile,
                               [dict(x, stufe=3) for x in _fr])[1]
check("https://haushalt.example.com/notfallordner" in _txt and "/e/notfallordner" not in _txt, "… Mail mit richtigem Link")
_l, _TL = login("nur-notfall", "partner12345")
check(post(_l, _TL, "/notfallordner/geprueft", {}).status_code == 403 and _nf in seite(_l, "/kalender"),
      "Nur Lesen: Erinnerung sehen, aber nicht bestätigen")
check(_nf not in seite(login("nur-kfz", "partner12345")[0], "/kalender"), "Ohne Recht für den Notfallordner keine Erinnerung")
post(c, T, "/notfallordner/geprueft", {})
_s = seite(c, "/notfallordner")
check("Zuletzt geprüft am" in _s and portal.fmt_date(portal.add_months(portal.TODAY(), 12)) in _s
      and _nf not in seite(c, "/kalender?tage=300") and _nf not in _s, "Bestätigt: nächste Erinnerung in einem Jahr")
check('data-label="Schaden-Hotline"' in seite(c, "/versicherungen"), "Versicherungen am Handy als Karten")

print("1.16 – System und Paperless")
check("MiB" in seite(c, "/admin/system") and portal.APP_VERSION in seite(c, "/admin/system")
      and _l.get("/admin/system").status_code == 403, "Systeminformationen nur für Admins")
check(_l.get("/admin/paperless/eingang").status_code == 403, "Dokumenteneingang nur für Admins")
_rid = nr(post(c, T, "/e/vertraege/neu", vertrag(bezeichnung="Hausrat", vertragsnummer="POL-4711")))
_pfad = f"/e/vertraege/{_rid}"
_auftrag = "aaaaaaaa-aaaa-4444-aaaa-aaaaaaaaaaaa"
_gesendet = []


class PapierTest(_FakePaperless):
    def antwort(self, daten, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(daten).encode())

    def do_POST(self):
        _gesendet.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
        self.antwort(_auftrag)

    def do_GET(self):
        doc = dict(id=60001, title="Jahresrechnung", created="2026-03-01", correspondent=7,
                   content="POL-4711 Rechnungsdatum: 03.02.2026 Gesamtbetrag 1.234,56 EUR")
        if self.path.startswith("/api/tasks/"):
            self.antwort(dict(results=[dict(task_id=_auftrag, status="SUCCESS", related_document_ids=[60002])]))
        elif self.path.startswith("/api/correspondents/"):
            self.antwort(dict(results=[dict(id=7, name="Beispielverein")]))
        elif self.path.startswith("/api/documents/60002/"):
            if "fields=" in self.path or "thumb/" in self.path:
                self.antwort({}, 404)
            else:
                self.antwort(dict(doc, id=60002, title="Aus dem Upload"))
        elif self.path.startswith("/api/documents/60001/"):
            self.antwort(doc)
        else:
            self.antwort(dict(results=[doc, dict(doc, id=60002, title="Aus dem Upload")]))


with http.server.HTTPServer(("127.0.0.1", 0), PapierTest) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    post(c, T, "/admin/paperless", dict(aktion="speichern", paperless_url=f"http://127.0.0.1:{server.server_port}",
                                        paperless_token="test"))
    _ein = "/admin/paperless/eingang"
    check("Vertragsnummer passt zu Hausrat" in seite(c, _ein), "Policennummer im Text erkannt")
    _neu = "/e/rechnungen/neu?beleg=60001"
    _formular = seite(c, _neu)
    check(all(w in _formular for w in ("Beispielverein", "1234,56", "2026-02-03", "Jahresrechnung")),
          "Rechnungsdaten zum Prüfen vorbelegt")
    _rechnung = nr(post(c, T, _neu, dict(bezeichnung="Geprüft", datum="2026-02-03", betrag="100", sichtbarkeit=portal.PRIVAT)))
    check(db().execute("SELECT 1 FROM belege WHERE entity='rechnungen' AND entity_id=? AND paperless_id=60001",
                       (_rechnung,)).fetchone() and c.get(_neu).status_code == 403,
          "Rechnung mit Beleg gespeichert, keine erneute Übernahme")
    _u = _pfad + "/papier"
    check(post(_l, _TL, _u, dict(aktion="senden")).status_code == 403, "Keine Uploads ohne Schreibrecht")
    post(c, T, _u, dict(aktion="senden", datei=(io.BytesIO(b"kein Bild"), "Beleg.jpg")))
    check(not _gesendet, "Ungültige Datei nicht gesendet")
    post(c, T, _u, dict(aktion="senden", datei=(io.BytesIO(b"%PDF-1.4\n%%EOF"), "Beleg.pdf")))
    check(_gesendet and _gesendet[0][0] == "/api/documents/post_document/" and b'name="document"' in _gesendet[0][1]
          and "data-papier" in seite(c, _pfad), "Beleg gesendet, Hintergrundauftrag gestartet")
    check(post(c, T, _u, dict(aktion="status")).status_code == 204 and "Aus dem Upload" in seite(c, _pfad)
          and "Aus dem Upload" not in seite(c, _ein), "Auftrag abgeschlossen und Beleg verknüpft")
    post(c, T, _u, dict(aktion="pruefen", nr="60002"))
    check("findet den Beleg nicht" in seite(c, _pfad), "Hinweis bei fehlendem Dokument")
    check(b"gefunden" in c.get("/paperless/60002/vorschau").data, "Warnung statt fehlendem Vorschaubild")
    _real = portal.paperless_request
    try:
        for _status, _ziel in (("STARTED", None), ("SUCCESS", 99), ("FAILURE", "Fehler")):
            portal.paperless_request = lambda *_a, **_kw: [dict(task_id=_auftrag, status=_status, related_document="99")]
            try:
                _result = portal.eingang.ergebnis(_auftrag)
            except portal.PaperlessError:
                _result = "Fehler"
            check(_result == _ziel, "Paperless-Auftrag mit Status " + _status)
    finally:
        portal.paperless_request = _real
    server.shutdown()

print()
if FEHLER:
    print(f"{len(FEHLER)} Prüfung(en) fehlgeschlagen:\n - " + "\n - ".join(FEHLER))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
print(json.dumps({"datenordner": DATA}))
