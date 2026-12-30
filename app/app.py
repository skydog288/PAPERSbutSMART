"""
PAPERSbutSMART – private Haushaltsverwaltung (Verträge, Fristen, Versicherungen, Immobilien, später KFZ …).
Flask + SQLite. Login mit 2FA, Rechte pro Modul,
Paperless-Anbindung, Protokoll, Backup und E-Mail-Erinnerungen.
"""
import base64
import csv
import datetime as dt
import hashlib
import hmac
import io
import ipaddress
import json
import re
import os
import secrets
import sqlite3
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from functools import lru_cache, wraps

from cryptography.fernet import Fernet, InvalidToken
from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

APP_VERSION = "1.16.0"
DATA_DIR = os.environ.get("DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "haushalt.db")
WARN_DAYS = int(os.environ.get("WARN_DAYS", "60"))  # Vorwarnzeit für Übersicht und Fristenkalender
REQUIRE_2FA = os.environ.get("REQUIRE_2FA", "0") == "1"
TODAY = lambda: dt.date.today()  # noqa: E731

# Paperless-ngx
PAPERLESS_URL = os.environ.get("PAPERLESS_URL", "").rstrip("/")            # für die API, z. B. http://paperless:8000
PAPERLESS_PUBLIC_URL = (os.environ.get("PAPERLESS_PUBLIC_URL") or PAPERLESS_URL).rstrip("/")  # für Links im Browser
PAPERLESS_TOKEN = os.environ.get("PAPERLESS_TOKEN", "")
PAPERLESS_VERIFY_SSL = os.environ.get("PAPERLESS_VERIFY_SSL", "1") != "0"
# Werte aus der Datei .env (über docker-compose.yml) – gelten, solange unter „Admin → Paperless“ nichts eingetragen ist
PAPERLESS_ENV = dict(url=PAPERLESS_URL, public=PAPERLESS_PUBLIC_URL, token=PAPERLESS_TOKEN, ssl=PAPERLESS_VERIFY_SSL)
BELEG_ENTITIES = ("vertraege", "termine", "konten", "einkommen", "schaeden", "notfallinfos")
BILD_ENTITIES = ("schaeden",)  # Fotos von Schäden; Immobilien und KFZ ergänzen unten
BILD_KATEGORIEN = ["Zustand / Übergabe", "Schaden", "Reparatur", "Zählerstand", "Sonstiges"]
BILD_DIR = os.path.join(DATA_DIR, "bilder")
BILD_MAX_PX = int(os.environ.get("BILD_MAX_PX", "2560"))

# Branding (Navy #1F3A5F, Orange #F28C28)
BRAND_NAME = os.environ.get("BRAND_NAME", "PAPERSbutSMART")
BRAND_SUBTITLE = os.environ.get("BRAND_SUBTITLE", "Verträge · Fristen · Dokumente")
BRAND_PRIMARY = os.environ.get("BRAND_PRIMARY", "#F28C28")
BRAND_ACCENT = os.environ.get("BRAND_ACCENT", "#F28C28")
BRAND_NAVY = os.environ.get("BRAND_NAVY", "#1F3A5F")
BRAND_THEME = os.environ.get("BRAND_THEME", "dark")  # dark | light | auto
BRANDING_FILES = ("logo.png", "background.jpg", "favicon.png")

os.makedirs(DATA_DIR, exist_ok=True)


# --------------------------------------------------------------------------
# Schlüssel (Session + Verschlüsselung)
# --------------------------------------------------------------------------
def _load_or_create_key(env_name, filename, generator):
    val = os.environ.get(env_name)
    if val:
        return val.encode() if isinstance(val, str) else val
    path = os.path.join(DATA_DIR, filename)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return fh.read().strip()
    key = generator()
    with open(path, "wb") as fh:
        fh.write(key)
    os.chmod(path, 0o600)
    return key


ENC_KEY = _load_or_create_key("ENCRYPTION_KEY", "encryption.key", Fernet.generate_key)
SESSION_KEY = _load_or_create_key("SECRET_KEY", "session.key", lambda: secrets.token_hex(32).encode())
fernet = Fernet(ENC_KEY)


def encrypt(value):
    if value in (None, ""):
        return ""
    return fernet.encrypt(str(value).encode()).decode()


def decrypt(value):
    if not value:
        return ""
    try:
        return fernet.decrypt(value.encode()).decode()
    except InvalidToken:
        return "⚠ nicht entschlüsselbar (falscher Schlüssel?)"


# --------------------------------------------------------------------------
# Datenmodell
# --------------------------------------------------------------------------
def F(name, label, type="text", **kw):
    return dict(name=name, label=label, type=type, **kw)



MODULES = {
    "core": dict(title="Haushalt", icon="🏠", desc="Haushaltsmitglieder und Benutzer – immer aktiv"),
    "vertraege": dict(title="Verträge & Fristen", icon="📄",
                      desc="Alle Verträge mit Kosten, Laufzeit und Kündigungsfrist, dazu Termine und Erinnerungen"),
    "konten": dict(title="Konten & Karten", icon="🏦",
                   desc="Girokonten, Tagesgeld, Kreditkarten, Depots – mit Inhaber und allen Abbuchungen"),
    "einkommen": dict(title="Arbeit & Einkommen", icon="💼",
                      desc="Arbeitsverträge und weitere Einnahmen je Person – Einnahmen gegen Ausgaben in der Übersicht"),
    "versicherungen": dict(title="Versicherungen", icon="🛡",
                           desc="Sparte, Deckung und Selbstbeteiligung je Versicherung, Schadenfälle mit Fotos, Lückencheck"),
    "immobilien": dict(title="Immobilien", icon="🏡",
                       desc="Gemietetes Zuhause und vermietete Objekte: Mietverträge, Mieteingänge, Kosten, Darlehen, "
                            "Nebenkostenabrechnung und Jahresübersicht für die Steuer"),
    "kfz": dict(title="KFZ", icon="🚗",
                desc="Fahrzeuge (mehrere pro Person): HU, Inspektion, Reifenwechsel, Werkstatt, Tankbuch, "
                     "Kosten pro Monat und pro km"),
    "rechnungen": dict(title="Rechnungen", icon="🧾",
                       desc="Kaufbelege mit Garantie-Erinnerung und steuerlich wichtige Rechnungen (Werbungskosten, "
                            "Krankheitskosten, Handwerker) mit Jahresübersicht"),
    "altersvorsorge": dict(title="Altersvorsorge", icon="🌅",
                           desc="Gesetzliche Rente, Betriebsrente, Riester/Rürup, Depot je Person – Rentenbeginn, "
                                "erwartete Rente und Rentenlücke"),
    "haushaltsbuch": dict(title="Haushaltsbuch", icon="🛒",
                          desc="Variable Ausgaben aus Kontoumsätzen (CSV-Import) und von Hand: Kategorien, Regeln, "
                               "Monatsbudgets, erkennt Verträge"),
    "notfall": dict(title="Notfallordner", icon="🆘",
                    desc="Alles Wichtige für den Ernstfall auf einen Blick – zum Ausdrucken oder als PDF"),
}
LEVELS = {"": 0, "lesen": 1, "bearbeiten": 2}
RECHTE_VORLAGEN = {
    "partner": ("Partner/in – alles pflegen", {m: "bearbeiten" for m in MODULES}),
    "lesen": ("Nur ansehen", {m: "lesen" for m in MODULES}),
}
# INSTALLED_MODULES: alle Module, die es gibt. Ein-/ausgeschaltet werden sie vom Admin unter „Module“.
# MODULES (docker-compose.yml) ist nur die Startauswahl, solange unter „Module“ noch nichts gespeichert wurde.
INSTALLED_MODULES = ["core"] + [m for m in MODULES if m != "core"]
START_MODULES = ["core"] + [m.strip() for m in os.environ.get("MODULES", ",".join(INSTALLED_MODULES[1:])).split(",")
                            if m.strip() in MODULES and m.strip() != "core"]
ENABLED_MODULES = list(INSTALLED_MODULES)  # wird in apply_modules() angepasst (dieselbe Liste, nicht neu zuweisen)

# Private Einträge: nur wer sie angelegt hat, sieht sie – auch Administratoren nicht.
PRIVAT = "nur für mich"
SICHTBARKEIT = ["gemeinsam", PRIVAT]
PRIVAT_HILFE = "„nur für mich“: Nur du siehst den Eintrag – auch Administratoren nicht."

VERTRAGS_KATEGORIEN = [
    "Versicherung", "Energie (Strom, Gas, Wärme)", "Wasser & Abwasser", "Internet & Telefon", "Mobilfunk",
    "Streaming & Abos", "Kredit & Finanzierung", "Konto & Karten", "Sparen & Altersvorsorge", "KFZ",
    "Wohnen & Miete", "Mitgliedschaft & Verein", "Gesundheit & Fitness", "Sonstiges"]
SPARTEN = ["", "Privathaftpflicht", "Hausrat", "Wohngebäude", "Berufsunfähigkeit", "Risikolebensversicherung",
           "Kfz-Haftpflicht / Kasko", "Rechtsschutz", "Unfall", "Krankenzusatz", "Zahnzusatz", "Pflegezusatz",
           "Auslandsreise-Kranken", "Reiserücktritt", "Tierhalterhaftpflicht", "Haus- und Grundbesitzerhaftpflicht",
           "Elementarschäden", "Glas", "Elektronik / Handy", "Kapitallebens- / Rentenversicherung", "Sonstige"]
NOTFALL_KATEGORIEN = ["Ansprechpartner", "Vorsorge & Vollmachten", "Dokumente & Aufbewahrungsort",
                      "Zugänge (Hinweise)", "Haus & Wohnung", "Gesundheit", "Sonstiges"]
SCHADEN_OFFEN = ("noch nicht gemeldet", "gemeldet", "in Bearbeitung")
EINKOMMENSARTEN = ["Vollzeit", "Teilzeit", "Minijob", "Ausbildung", "Werkstudent", "Selbstständig / Freiberuflich",
                   "Rente / Pension", "Elterngeld", "Kindergeld", "Mieteinnahmen", "Sonstiges Einkommen"]
KONTOARTEN = ["Girokonto", "Gemeinschaftskonto", "Tagesgeld", "Sparkonto", "Festgeld", "Kreditkarte",
              "Depot", "Bausparvertrag", "PayPal / Online", "Sonstiges"]
ZAHLWEISEN = {"monatlich": 1, "vierteljährlich": 3, "halbjährlich": 6, "jährlich": 12, "einmalig": 0}

ALL_ENTITIES = {
    "personen": dict(
        title="Haushaltsmitglieder", singular="Person", icon="👤", module="core",
        display=["vorname", "nachname"], display_sep=" ",
        fields=[
            F("vorname", "Vorname", required=True),
            F("nachname", "Nachname"),
            F("geburtsdatum", "Geburtsdatum", "date"),
            F("email", "E-Mail", "email"),
            F("telefon", "Telefon / Handy", "tel"),
            F("adresse", "Adresse", "textarea", rows=2, help="Absender für Kündigungsschreiben",
              placeholder="z. B. Musterstraße 1, 12345 Musterstadt"),
            F("notiz", "Notiz", "textarea"),
        ],
        list_cols=["vorname", "nachname", "email", "telefon", "_einnahmen", "_konten", "_vertraege"],
    ),
    # ---------------------------------------------------------------- Konten & Karten
    "konten": dict(
        title="Konten & Karten", singular="Konto", icon="🏦", module="konten",
        display=["bezeichnung", "bank"], display_sep=" · ", default_sort="bezeichnung",
        fields=[
            F("bezeichnung", "Bezeichnung", required=True, section="Konto",
              placeholder="z. B. Gemeinschaftskonto, Girokonto Max, Visa"),
            F("kontoart", "Art", "select", options=KONTOARTEN, default="Girokonto"),
            F("bank", "Bank / Anbieter", suggest=True, placeholder="z. B. Sparkasse, DKB, ING, PayPal"),
            F("person_id", "Kontoinhaber", "ref", ref="personen"),
            F("person2_id", "Zweiter Inhaber", "ref", ref="personen", help="Bei Gemeinschaftskonten"),
            F("iban", "IBAN", "secret", help="Wird verschlüsselt gespeichert, jede Anzeige steht im Protokoll."),
            F("iban_ende", "IBAN endet auf", placeholder="z. B. 4711",
              help="Die letzten 4 Ziffern – zum schnellen Erkennen in Listen und Auswahlfeldern"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam", help=PRIVAT_HILFE),
            F("status", "Status", "select", options=["aktiv", "aufgelöst"], default="aktiv"),
            F("karte_gueltig_bis", "Karte gültig bis", "date", section="Karte & Kosten",
              help="Steht auf der Karte nur Monat/Jahr (z. B. 08/28), den letzten Tag des Monats eintragen. "
                   "Erscheint als Frist im Kalender."),
            F("gebuehr", "Kontoführung (€)", "money"),
            F("gebuehr_zahlweise", "Gebühr fällig", "select", options=list(ZAHLWEISEN), default="monatlich"),
            F("dispo", "Dispo- / Kreditrahmen (€)", "money"),
            F("onlinebanking", "Online-Banking", "url", section="Zugang", placeholder="https://…"),
            F("bitwarden", "Bitwarden-Eintrag", "url", placeholder="https://vault.bitwarden.com/#/vault?itemId=…",
              help="Link zum Eintrag in Bitwarden – Zugangsdaten gehören nicht ins Portal."),
            F("notiz", "Notiz", "textarea", section="Sonstiges"),
        ],
        list_cols=["bezeichnung", "kontoart", "bank", "person_id", "iban_ende", "_eingaenge", "_abbuchungen", "_anzahl_abb",
                   "status"],
    ),
    # ---------------------------------------------------------------- Arbeit & Einkommen
    "einkommen": dict(
        title="Arbeitsverträge & Einkommen", singular="Arbeitsvertrag / Einkommen", icon="💼", module="einkommen",
        display=["arbeitgeber", "position"], display_sep=" · ", default_sort="arbeitgeber",
        fields=[
            F("arbeitgeber", "Arbeitgeber / zahlende Stelle", required=True, section="Arbeitsvertrag",
              placeholder="z. B. Muster GmbH, Deutsche Rentenversicherung, Familienkasse"),
            F("art", "Art", "select", options=EINKOMMENSARTEN, default="Vollzeit"),
            F("person_id", "Person", "ref", ref="personen", required=True),
            F("position", "Tätigkeit / Position", suggest=True, placeholder="z. B. Sachbearbeiter/in"),
            F("personalnummer", "Personalnummer"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam", help=PRIVAT_HILFE),
            F("status", "Status", "select", options=["aktiv", "gekündigt", "beendet"], default="aktiv"),
            F("beginn", "Beginn", "date", section="Laufzeit"),
            F("probezeit_bis", "Probezeit bis", "date"),
            F("befristet_bis", "Befristet bis", "date", help="Leer = unbefristet"),
            F("ende", "Endet am", "date", help="Bei Kündigung oder Rentenbeginn"),
            F("kuendigungsfrist", "Kündigungsfrist", placeholder="z. B. 3 Monate zum Quartalsende"),
            F("wochenstunden", "Wochenstunden", "number"),
            F("urlaubstage", "Urlaubstage pro Jahr", "int"),
            F("brutto_monat", "Brutto pro Monat (€)", "money", section="Gehalt"),
            F("netto_monat", "Netto pro Monat (€)", "money",
              help="Auszahlungsbetrag laut Abrechnung – zählt als Einnahme in der Übersicht"),
            F("gehaelter_jahr", "Gehälter pro Jahr", "number", default="12", help="z. B. 12, 13 oder 13,5"),
            F("sonder_netto_jahr", "Sonderzahlungen netto pro Jahr (€)", "money",
              help="Urlaubsgeld, Bonus usw., soweit nicht schon in „Gehälter pro Jahr“ enthalten"),
            F("konto_id", "Geht ein auf", "ref", ref="konten"),
            F("mitarbeiterportal", "Mitarbeiterportal", "url", section="Zugang", placeholder="https://…",
              help="z. B. Portal für Gehaltsabrechnungen"),
            F("bitwarden", "Bitwarden-Eintrag", "url", placeholder="https://vault.bitwarden.com/#/vault?itemId=…"),
            F("notiz", "Notiz", "textarea", section="Sonstiges"),
        ],
        list_cols=["arbeitgeber", "art", "person_id", "position", "_netto", "beginn", "befristet_bis", "status",
                   "_belege"],
    ),
    # ---------------------------------------------------------------- Versicherungen
    "schaeden": dict(
        title="Schadenfälle", singular="Schadenfall", icon="💥", module="versicherungen",
        display=["titel"], display_sep="", default_sort="datum", default_desc=True,
        fields=[
            F("titel", "Was ist passiert?", required=True, section="Schaden",
              placeholder="z. B. Wasserschaden Küche, Steinschlag Windschutzscheibe"),
            F("vertrag_id", "Versicherung", "ref", ref="vertraege", required=True, ref_filter="versicherung"),
            F("datum", "Schadentag", "date", required=True),
            F("fahrzeug_id", "Fahrzeug", "ref", ref="fahrzeuge", module="kfz", help="Bei Unfall, Steinschlag usw."),
            F("status", "Status", "select", options=list(SCHADEN_OFFEN) + ["reguliert", "abgelehnt", "zurückgezogen"],
              default="gemeldet"),
            F("gemeldet_am", "Gemeldet am", "date"),
            F("schadennummer", "Schadennummer"),
            F("sachbearbeiter", "Sachbearbeiter / Kontakt"),
            F("wiedervorlage", "Nachfragen am", "date", help="Erscheint als Frist, solange der Schaden offen ist"),
            F("forderung", "Geltend gemacht (€)", "money", section="Geld"),
            F("erstattet", "Erstattet (€)", "money"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam", help=PRIVAT_HILFE),
            F("beschreibung", "Beschreibung / Verlauf", "textarea", rows=5, section="Sonstiges"),
        ],
        list_cols=["datum", "titel", "vertrag_id", "status", "forderung", "erstattet", "_belege", "_bilder"],
    ),
    # ---------------------------------------------------------------- Notfallordner
    "notfallinfos": dict(
        title="Notfall-Infos", singular="Notfall-Info", icon="🆘", module="notfall",
        display=["titel"], display_sep="", default_sort="kategorie",
        fields=[
            F("titel", "Titel", required=True, section="Eintrag",
              placeholder="z. B. Hausarzt, Testament, Patientenverfügung, Ersatzschlüssel, Bitwarden-Notfallzugriff"),
            F("kategorie", "Kategorie", "select", options=NOTFALL_KATEGORIEN, default="Ansprechpartner"),
            F("person_id", "Betrifft", "ref", ref="personen"),
            F("ansprechpartner", "Name / Stelle", placeholder="z. B. Hausarzt Dr. Mustermann, Notariat, Nachbarin"),
            F("telefon", "Telefon", "tel"),
            F("email", "E-Mail", "email"),
            F("ort", "Wo liegt es?", placeholder="z. B. Ordner „Vorsorge“, Arbeitszimmer, Schrank links"),
            F("hinweis", "Was ist zu tun?", "textarea", rows=4),
            F("reihenfolge", "Reihenfolge", "int", help="Kleinere Zahl steht weiter oben"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
              help="Im Notfall soll der Partner das sehen – darum besser „gemeinsam“."),
        ],
        list_cols=["kategorie", "titel", "person_id", "ansprechpartner", "telefon", "ort", "_belege"],
    ),
    # ---------------------------------------------------------------- Verträge & Fristen
    "vertraege": dict(
        title="Verträge", singular="Vertrag", icon="📄", module="vertraege",
        display=["bezeichnung", "anbieter"], display_sep=" · ", default_sort="bezeichnung",
        fields=[
            F("bezeichnung", "Bezeichnung", required=True, section="Vertrag",
              placeholder="z. B. Hausratversicherung, Strom, Netflix"),
            F("kategorie", "Kategorie", "select", options=VERTRAGS_KATEGORIEN, default="Versicherung"),
            F("anbieter", "Anbieter", suggest=True, placeholder="z. B. HUK-Coburg, Stadtwerke, Telekom"),
            F("tarif", "Tarif / Produkt", suggest=True),
            F("vertragsnummer", "Vertrags- / Policennummer"),
            F("kundennummer", "Kundennummer"),
            F("person_id", "Vertragsinhaber", "ref", ref="personen"),
            F("immobilie_id", "Gehört zu Immobilie", "ref", ref="immobilien", module="immobilien",
              help="z. B. Strom, Internet oder Gebäudeversicherung eines Hauses"),
            F("fahrzeug_id", "Gehört zu Fahrzeug", "ref", ref="fahrzeuge", module="kfz",
              help="z. B. Kfz-Versicherung, Leasing, Finanzierung oder Schutzbrief – zählt dann zu den Kosten des "
                   "Fahrzeugs"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam", help=PRIVAT_HILFE),
            F("status", "Status", "select", options=["aktiv", "gekündigt", "beendet"], default="aktiv"),
            F("sparte", "Sparte", "select", options=SPARTEN, default="", module="versicherungen", gruppe="vers",
              section="Versicherung", help="Für Versicherungsübersicht und Lückencheck"),
            F("versicherte", "Versichert ist", module="versicherungen", gruppe="vers",
              placeholder="z. B. Familie, Wohnung Musterstr. 1, AB-CD 123"),
            F("deckungssumme", "Deckungssumme / Leistung", module="versicherungen", gruppe="vers",
              placeholder="z. B. 50 Mio. € pauschal, BU-Rente 1.500 €/Monat"),
            F("selbstbeteiligung", "Selbstbeteiligung (€)", "money", module="versicherungen", gruppe="vers"),
            F("schadenhotline", "Schaden-Hotline", "tel", module="versicherungen", gruppe="vers"),
            F("vermittler", "Vermittler / Makler", module="versicherungen", gruppe="vers", suggest=True),
            F("vermittler_kontakt", "Kontakt Vermittler", module="versicherungen", gruppe="vers",
              placeholder="Telefon oder E-Mail"),
            F("beitrag", "Beitrag (€)", "money", section="Kosten", placeholder="z. B. 12,50"),
            F("zahlweise", "Zahlweise", "select", options=list(ZAHLWEISEN), default="monatlich"),
            F("konto_id", "Abbuchung von", "ref", ref="konten",
              help="Konto oder Karte, von dem der Beitrag abgeht. Neue Konten unter „Konten & Karten“ anlegen."),
            F("beginn", "Vertragsbeginn", "date", section="Laufzeit & Kündigung"),
            F("laufzeit_monate", "Mindestlaufzeit (Monate)", "int", default="12",
              help="Erste feste Laufzeit, z. B. 12 oder 24. Ohne Mindestlaufzeit: 1"),
            F("verlaengerung_monate", "Verlängert sich um (Monate)", "int", default="12",
              help="Nach Ablauf: 12 = jährlich (typisch bei Versicherungen), 1 = monatlich kündbar, 0 = endet von selbst"),
            F("kuendigungsfrist_monate", "Kündigungsfrist (Monate)", "int", default="3",
              help="Vor Ende der Laufzeit, z. B. 3 bei Versicherungen, 1 bei vielen Handy- und Stromverträgen"),
            F("ende_manuell", "Laufzeitende (fest)", "date",
              help="Optional – überschreibt die Berechnung aus Beginn + Laufzeit, z. B. „Ablauf 01.01.“ laut Police"),
            F("gekuendigt_zum", "Gekündigt zum", "date", help="Nur bei Status „gekündigt“"),
            F("kundenportal", "Kundenportal", "url", section="Zugang & Kontakt",
              placeholder="https://…", help="Adresse der Anmeldeseite beim Anbieter"),
            F("bitwarden", "Bitwarden-Eintrag", "url", placeholder="https://vault.bitwarden.com/#/vault?itemId=…",
              help="Link zum Eintrag in Bitwarden: im Web-Tresor den Eintrag öffnen und die Adresse oben kopieren. "
                   "Passwörter selbst gehören nicht ins Portal."),
            F("hotline", "Hotline", "tel"),
            F("kontakt_email", "E-Mail beim Anbieter", "email"),
            F("anbieter_adresse", "Adresse des Anbieters", "textarea", rows=2, help="Für das Kündigungsschreiben"),
            F("notiz", "Notiz", "textarea", section="Sonstiges"),
        ],
        list_cols=["bezeichnung", "kategorie", "anbieter", "person_id", "_monatlich", "_ende", "_kuendigen_bis",
                   "status", "_belege"],
    ),
    "termine": dict(
        title="Termine & Erinnerungen", singular="Termin", icon="⏰", module="vertraege",
        extra_cols=[("tag_anker", "INTEGER")],  # eigentlicher Monatstag, z. B. 31 – auch wenn der Termin am 28.02. liegt
        display=["titel"], display_sep="", default_sort="datum",
        fields=[
            F("titel", "Titel", required=True,
              placeholder="z. B. Personalausweis läuft ab, Schornsteinfeger, Steuererklärung"),
            F("datum", "Fällig am", "date", required=True),
            F("kategorie", "Kategorie", "select", options=[
                "Ausweis & Dokumente", "Haus & Wohnung", "Fahrzeug", "Steuer & Finanzen", "Gesundheit", "Vertrag",
                "Sonstiges"], default="Sonstiges"),
            F("wiederholung_monate", "Wiederholt sich alle … Monate", "int",
              help="z. B. 12 = jährlich. Mit „✓ Erledigt“ rückt der Termin dann von selbst weiter. Leer = einmalig."),
            F("person_id", "Betrifft", "ref", ref="personen"),
            F("vertrag_id", "Gehört zu Vertrag", "ref", ref="vertraege"),
            F("immobilie_id", "Gehört zu Immobilie", "ref", ref="immobilien", module="immobilien"),
            F("fahrzeug_id", "Gehört zu Fahrzeug", "ref", ref="fahrzeuge", module="kfz"),
            F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam", help=PRIVAT_HILFE),
            F("status", "Status", "select", options=["offen", "erledigt"], default="offen"),
            F("notiz", "Notiz", "textarea"),
        ],
        list_cols=["datum", "titel", "kategorie", "person_id", "vertrag_id", "_wiederholung", "status", "_belege"],
    ),
}

# Größere Module als eigene Dateien. Ein neues Modul braucht nur den Import und einen Eintrag in
# ERWEITERUNGEN: app.py übernimmt dann Tabellen, Belege, Fotos, berechnete Spalten und Paperless-Suche
# und ruft automatisch auf, was die Datei davon hat: anreichern, fristen, computed, row_class,
# detail_extra, after_save, register.
import immobilien  # noqa: E402
import kfz  # noqa: E402
import rechnungen  # noqa: E402
import symbole  # noqa: E402
import altersvorsorge  # noqa: E402
import haushaltsbuch  # noqa: E402
import mail_modul  # noqa: E402
import vertrag_extras  # noqa: E402
import eingang  # noqa: E402
import wartung  # noqa: E402

ERWEITERUNGEN = [immobilien, kfz, rechnungen, altersvorsorge, haushaltsbuch]
for _m in ERWEITERUNGEN:
    ALL_ENTITIES.update(_m.entities(F, SICHTBARKEIT, PRIVAT_HILFE))
    BELEG_ENTITIES += tuple(getattr(_m, "BELEG_ENTITIES", ()))
    BILD_ENTITIES += tuple(getattr(_m, "BILD_ENTITIES", ()))


def _hook(name):
    """Die Funktion `name` aller Erweiterungsmodule, die sie haben."""
    return [(m, getattr(m, name)) for m in ERWEITERUNGEN if hasattr(m, name)]


COMPUTED_MODULE = {"_netto": "einkommen", "_einnahmen": "einkommen", "_eingaenge": "einkommen",
                   "_vertraege": "vertraege", "_abbuchungen": "vertraege", "_anzahl_abb": "vertraege",
                   "_konten": "konten",
                   **{c: m.MODUL for m in ERWEITERUNGEN for c in getattr(m, "COMPUTED_LABELS", {})}}
ENTITIES = {}
for _e in ALL_ENTITIES.values():  # vollständige Definition merken, "fields"/"list_cols" sind die aktiven
    _e["all_fields"], _e["all_cols"] = list(_e["fields"]), list(_e["list_cols"])


def apply_modules(disabled=()):
    """Setzt die aktiven Module und filtert Entitäten, Felder und Spalten danach (Daten bleiben unberührt)."""
    ENABLED_MODULES[:] = [m for m in INSTALLED_MODULES if m == "core" or m not in disabled]
    ENTITIES.clear()
    for k, e in ALL_ENTITIES.items():
        e["fields"] = [f for f in e["all_fields"]
                       if (f["type"] != "ref" or ALL_ENTITIES[f["ref"]]["module"] in ENABLED_MODULES)
                       and f.get("module", "core") in ENABLED_MODULES]
        names = {f["name"] for f in e["fields"]}
        e["list_cols"] = [c for c in e["all_cols"] if COMPUTED_MODULE.get(c, "core") in ENABLED_MODULES
                          and (c.startswith("_") or c in names)]
        if e["module"] in ENABLED_MODULES:
            ENTITIES[k] = e


apply_modules()

COMPUTED_LABELS = {
    "_vertraege": "Verträge", "_monatlich": "pro Monat", "_ende": "Laufzeit bis", "_kuendigen_bis": "Kündigen bis",
    "_belege": "Belege", "_wiederholung": "Wiederholung", "_abbuchungen": "Abbuchungen / Monat",
    "_anzahl_abb": "Verträge", "_konten": "Konten", "_netto": "netto / Monat (Ø)", "_einnahmen": "Einnahmen / Monat",
    "_eingaenge": "Eingänge / Monat",
    **{c: t for m in ERWEITERUNGEN for c, t in getattr(m, "COMPUTED_LABELS", {}).items()},
}

ROLES = {"admin": "Administrator", "user": "Benutzer", "editor": "Bearbeiter (alt)", "viewer": "Leser (alt)"}


def field_map(entity):
    return {f["name"]: f for f in ENTITIES[entity]["fields"]}


# --------------------------------------------------------------------------
# Datenbank
# --------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=15)  # bei gleichzeitigem Speichern kurz warten statt Fehler
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def init_db():
    db = sqlite3.connect(DB_PATH, timeout=15)
    # WAL: Lesen und Schreiben blockieren sich nicht gegenseitig (mehrere Benutzer gleichzeitig)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'editor', created TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS audit (
        id INTEGER PRIMARY KEY, ts TEXT, username TEXT, ip TEXT, action TEXT,
        entity TEXT, entity_id INTEGER, detail TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS bilder (
        id INTEGER PRIMARY KEY, entity TEXT NOT NULL, entity_id INTEGER NOT NULL, datei TEXT NOT NULL,
        kategorie TEXT, beschreibung TEXT, aufgenommen TEXT, breite INTEGER, hoehe INTEGER, bytes INTEGER,
        created TEXT, username TEXT)""")
    ucols = {r[1] for r in db.execute("PRAGMA table_info(users)")}
    for col, typ in (("totp_secret", "TEXT"), ("totp_enabled", "INTEGER DEFAULT 0"), ("totp_last", "INTEGER"),
                     ("recovery", "TEXT"), ("rechte", "TEXT"), ("person_id", "INTEGER"),
                     ("email", "TEXT"), ("benachrichtigung", "TEXT"), ("ics_salz", "TEXT")):
        if col not in ucols:
            db.execute(f"ALTER TABLE users ADD COLUMN {col} {typ}")
    db.execute("""CREATE TABLE IF NOT EXISTS belege (
        id INTEGER PRIMARY KEY, entity TEXT NOT NULL, entity_id INTEGER NOT NULL, paperless_id INTEGER NOT NULL,
        titel TEXT, datum TEXT, korrespondent TEXT, created TEXT, username TEXT,
        UNIQUE(entity, entity_id, paperless_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS papierkorb (
        id INTEGER PRIMARY KEY, entity TEXT NOT NULL, titel TEXT, sichtbarkeit TEXT, owner_id INTEGER,
        geloescht TEXT NOT NULL, username TEXT, daten TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS beitragsverlauf (
        id INTEGER PRIMARY KEY, vertrag_id INTEGER NOT NULL, gueltig_ab TEXT NOT NULL, beitrag TEXT, zahlweise TEXT,
        created TEXT)""")
    for name, ent in ALL_ENTITIES.items():
        # owner_id: wer den Eintrag angelegt hat (für „nur für mich“)
        db.execute(f"CREATE TABLE IF NOT EXISTS {name} (id INTEGER PRIMARY KEY, created TEXT, updated TEXT, "
                   f"owner_id INTEGER)")
        existing = {r[1] for r in db.execute(f"PRAGMA table_info({name})")}
        if "owner_id" not in existing:
            db.execute(f"ALTER TABLE {name} ADD COLUMN owner_id INTEGER")
        for f in ent["all_fields"]:
            if f["name"] not in existing:  # automatische Migration bei Updates
                sqltype = "INTEGER" if f["type"] in ("ref", "int") else "TEXT"
                db.execute(f"ALTER TABLE {name} ADD COLUMN {f['name']} {sqltype}")
        for col, sqltype in ent.get("extra_cols", ()):  # interne Spalten ohne Formularfeld (z. B. für Importe)
            if col not in existing:
                db.execute(f"ALTER TABLE {name} ADD COLUMN {col} {sqltype}")
    # v1.12.1: Importe und Regeln haben jetzt „Sichtbar für“. Was nur aus privaten Umsätzen stammt, wird privat.
    db.create_function("klein", 1, lambda t: (t or "").lower())
    nur_privat = ("EXISTS (SELECT 1 FROM buchungen b WHERE {0} AND b.sichtbarkeit=? AND b.owner_id IS t.owner_id) "
                  "AND NOT EXISTS (SELECT 1 FROM buchungen b WHERE {0} AND COALESCE(b.sichtbarkeit,'')<>?)")
    for tab, passt in (("hb_importe", "b.import_id=t.id"),
                       ("hb_regeln", "instr(klein(COALESCE(b.empfaenger,'') || ' ' || COALESCE(b.zweck,'')), "
                                     "klein(t.suchbegriff)) > 0")):
        db.execute(f"UPDATE {tab} AS t SET sichtbarkeit=? WHERE sichtbarkeit IS NULL AND " + nur_privat.format(passt),
                   (PRIVAT, PRIVAT, PRIVAT))
        db.execute(f"UPDATE {tab} SET sichtbarkeit=? WHERE sichtbarkeit IS NULL", (SICHTBARKEIT[0],))
    for idx, sql in (("ix_bilder", "bilder(entity, entity_id)"), ("ix_belege", "belege(entity, entity_id)"),
                     ("ix_belege_pl", "belege(paperless_id)"), ("ix_termine_datum", "termine(datum)")):
        db.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON {sql}")
    # v1.1: neues Modul Konten – wer Verträge sehen/pflegen darf, bekommt dasselbe Recht für Konten
    for uid, rechte in db.execute("SELECT id, rechte FROM users WHERE rechte IS NOT NULL").fetchall():
        try:
            r = json.loads(rechte)
        except ValueError:
            continue
        # neue Module (Konten 1.1, Einkommen 1.2, Versicherungen/Notfall 1.3, Immobilien 1.4, KFZ 1.5,
        # Rechnungen 1.7): Recht wie Verträge
        neu = {m: r["vertraege"] for m in ("konten", "einkommen", "versicherungen", "notfall", "immobilien", "kfz",
                                           "rechnungen")
               if m not in r and r.get("vertraege")}
        # Altersvorsorge 1.9: zeigt Einkommen und Renten – darum Recht wie „Arbeit & Einkommen“
        if "altersvorsorge" not in r and (neu.get("einkommen") or r.get("einkommen")):
            neu["altersvorsorge"] = neu.get("einkommen") or r["einkommen"]
        # Haushaltsbuch 1.10: Kontoumsätze – Recht wie „Konten & Karten“
        if "haushaltsbuch" not in r and (neu.get("konten") or r.get("konten")):
            neu["haushaltsbuch"] = neu.get("konten") or r["konten"]
        if neu:
            db.execute("UPDATE users SET rechte=? WHERE id=?", (json.dumps({**r, **neu}), uid))
    # v1.1: bisherige Freitext-Angabe „Abbuchung von“ → eigene Konten, Verträge werden zugeordnet
    alt = "konto" in {r[1] for r in db.execute("PRAGMA table_info(vertraege)")}
    for vid, txt, owner, sicht in (db.execute("SELECT id, konto, owner_id, sichtbarkeit FROM vertraege "
                                              "WHERE konto_id IS NULL AND COALESCE(konto,'') <> ''").fetchall()
                                   if alt else []):
        kid = db.execute("SELECT id FROM konten WHERE lower(bezeichnung)=lower(?)", (txt.strip(),)).fetchone()
        if not kid:
            now = dt.datetime.now().isoformat(timespec="seconds")
            kid = (db.execute("INSERT INTO konten (bezeichnung, kontoart, status, sichtbarkeit, owner_id, created, "
                              "updated) VALUES (?,?,?,?,?,?,?)",
                              (txt.strip(), "Girokonto", "aktiv", sicht or "gemeinsam", owner, now, now)).lastrowid,)
        db.execute("UPDATE vertraege SET konto_id=?, konto='' WHERE id=?", (kid[0], vid))
    db.execute("CREATE TABLE IF NOT EXISTS portal_settings (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS abgemeldet (sid TEXT PRIMARY KEY, ts REAL NOT NULL)")
    # Prüfwert: Beim Wiederherstellen lässt sich so erkennen, ob Schlüssel und Datenbank zusammengehören
    db.execute("INSERT OR IGNORE INTO portal_settings (key, value) VALUES ('schluessel_probe', ?)",
               (encrypt("ok"),))
    # v1.15: Notfallordner einmal im Jahr prüfen – die erste Erinnerung kommt 30 Tage nach dem Einrichten bzw. Update
    db.execute("INSERT OR IGNORE INTO portal_settings (key, value) VALUES ('notfall_start', ?)",
               (TODAY().isoformat(),))
    # Initialer Administrator
    if not db.execute("SELECT 1 FROM users").fetchone():
        user = os.environ.get("ADMIN_USER", "admin")
        pw = os.environ.get("ADMIN_PASSWORD")
        if not pw:
            pw = secrets.token_urlsafe(12)
            print("=" * 64, flush=True)
            print(f" Erster Start: Benutzer '{user}' angelegt, Passwort: {pw}", flush=True)
            print(" Bitte nach dem Login unter 'Mein Konto' ändern!", flush=True)
            print("=" * 64, flush=True)
        db.execute("INSERT INTO users (username, password, role, created) VALUES (?,?,?,?)",
                   (user, generate_password_hash(pw), "admin", dt.datetime.now().isoformat(timespec="seconds")))
    # v1.13.1: höchste je vergebene Benutzer-Nummer. Für die Zeit davor zählen auch Nummern, die nur noch an Einträgen
    # hängen, und jede protokollierte Löschung.
    if not db.execute("SELECT 1 FROM portal_settings WHERE key='benutzer_nr'").fetchone():
        nr = max(db.execute(f"SELECT COALESCE(MAX({sp}), 0) FROM {tab}").fetchone()[0]
                 for tab, sp in [("users", "id"), ("papierkorb", "owner_id")] + [(e, "owner_id") for e in ALL_ENTITIES])
        nr += db.execute("SELECT COUNT(*) FROM audit WHERE action='Benutzer gelöscht'").fetchone()[0]
        db.execute("INSERT INTO portal_settings (key, value) VALUES ('benutzer_nr', ?)", (str(nr),))
    db.execute("INSERT INTO portal_settings (key, value) VALUES ('app_version', ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (APP_VERSION,))
    db.commit()
    db.close()


def neue_benutzer_nr(db):
    """Nummer für einen neuen Benutzer. Nummern gelöschter Benutzer werden nie wieder vergeben – sonst würde der neue
    deren private Einträge und den Kalender-Link erben."""
    db.execute("UPDATE portal_settings SET value=MAX(CAST(value AS INTEGER), (SELECT COALESCE(MAX(id), 0) FROM users)) "
               "+ 1 WHERE key='benutzer_nr'")
    return int(db.execute("SELECT value FROM portal_settings WHERE key='benutzer_nr'").fetchone()[0])


def audit(action, entity=None, entity_id=None, detail=""):
    db = get_db()
    db.execute("INSERT INTO audit (ts, username, ip, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?,?)",
               (dt.datetime.now().isoformat(timespec="seconds"), session.get("user", "-"),
                client_ip(), action, entity, entity_id, detail))
    db.commit()  # sofort speichern – sonst geht der Eintrag verloren, wenn danach nichts mehr gespeichert wird


AUDIT_PRIVAT = "🔒 privater Eintrag"


def audit_verbergen(entity, rid):
    """Vor dem Löschen eines privaten Eintrags: Namen und Werte aus dem Protokoll nehmen. Danach ließe sich nicht mehr
    erkennen, dass er privat war."""
    get_db().execute("UPDATE audit SET detail=? WHERE entity=? AND entity_id=? AND COALESCE(detail,'')<>''",
                     (AUDIT_PRIVAT, entity, rid))


def intern(ziel):
    """Ziel einer Weiterleitung, wenn es eine Seite im Portal ist – sonst leer (schützt vor Links auf fremde Seiten)."""
    return ziel if ziel and re.fullmatch(r"/(?![/\\])[^\\\x00-\x20\x7f]*", ziel) else ""


def csv_text(v):
    """Text für CSV-Dateien: Was Excel als Formel ausführen würde (=, +, -, @ am Anfang), bekommt ein ' davor.
    Telefonnummern und Zahlen wie +49 … bleiben, wie sie sind."""
    if isinstance(v, str) and re.match(r"[=+\-@\t\r]", v) and not re.fullmatch(r"[+\-][\d\s.,/()\-]*", v):
        return "'" + v
    return v


def client_ip():
    """IP des Aufrufers. Hinter dem Reverse-Proxy (TRUSTED_PROXY oder BEHIND_PROXY=1) setzt ProxyFix die echte Adresse.
    Den Kopf X-Forwarded-For selbst auszuwerten wäre unsicher: den kann jeder Aufrufer frei erfinden."""
    return request.remote_addr or "-"


# --------------------------------------------------------------------------
# Hilfsfunktionen: Datum, Zahlen, Laufzeiten
# --------------------------------------------------------------------------
def parse_date(s):
    if not s:
        return None
    if type(s) is dt.date:
        return s
    return _parse_date_str(str(s).strip())


@lru_cache(maxsize=65536)
def _parse_date_str(s):
    """Datumstext -> Datum. Zwischengespeichert, weil pro Seitenaufruf tausende Daten umgewandelt werden."""
    if len(s) == 10 and s[4] == "-" and s[7] == "-":  # Normalfall aus der Datenbank: 2025-01-31
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def add_months(d, months):
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, monthrange(y, m)[1])
    return dt.date(y, m, day)


def to_int(v, default=0):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        f = to_float(v) if v not in (None, "") else None
        return int(round(f)) if f is not None else default


def to_float(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):  # schon eine Zahl – nicht als Text deuten
        return float(v)  # (sonst würde 477.145 als „477.145“ mit Tausenderpunkt gelesen)
    s = str(v).replace("€", "").replace(" ", "").replace("\u00a0", "").strip()
    if "," in s:  # deutsches Format 1.234,56
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):  # 1.800 bzw. 12.500.000 = Tausenderpunkte
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def contract_dates(r):
    """Berechnet aktuelles Laufzeitende und letzten Kündigungstermin.
    tage = Tage bis zur nächsten wichtigen Frist (Kündigungstag bzw. Vertragsende)."""
    today = TODAY()
    res = {"ende": None, "kuendigen_bis": None, "tage": None, "hinweis": "", "endet_selbst": False}
    if r.get("status") == "beendet":
        res["hinweis"] = "beendet"
        return res
    if r.get("status") == "gekündigt":
        res["ende"] = parse_date(r.get("gekuendigt_zum"))
        res["hinweis"] = "gekündigt"
        if res["ende"]:
            res["tage"] = (res["ende"] - today).days
        return res
    beginn = parse_date(r.get("beginn"))
    laufzeit = to_int(r.get("laufzeit_monate"), 12) or 1
    verl = to_int(r.get("verlaengerung_monate"), 0)
    frist = to_int(r.get("kuendigungsfrist_monate"), 0)
    ende = parse_date(r.get("ende_manuell"))
    if not ende:
        if not beginn:
            return res
        ab = beginn, laufzeit
        ende = add_months(beginn, laufzeit) - dt.timedelta(days=1)
    else:
        ab = ende + dt.timedelta(days=1), 0
    if verl <= 0:  # befristet: endet von selbst, Kündigung nicht nötig
        res.update(ende=ende, tage=(ende - today).days, endet_selbst=True,
                   hinweis="Laufzeit abgelaufen" if ende < today else "endet von selbst")
        return res
    kuend = add_months(ende, -frist) if frist else ende
    # automatisch verlängern, solange die Kündigungsfrist bereits verstrichen ist
    guard = 0
    while kuend < today and guard < 2000:
        guard += 1
        # immer vom Anfang aus rechnen – sonst bliebe ein Vertrag vom 31. nach dem Februar für immer beim 28.
        ende = add_months(ab[0], ab[1] + verl * guard) - dt.timedelta(days=1)
        kuend = add_months(ende, -frist) if frist else ende
    res["ende"], res["kuendigen_bis"] = ende, kuend
    res["tage"] = (kuend - today).days
    return res


def einkommen_monat(r, feld="netto_monat"):
    """Durchschnittliches Einkommen pro Monat (inkl. 13. Gehalt und Sonderzahlungen), 0 wenn beendet."""
    if r.get("status") == "beendet":
        return 0.0
    ende = parse_date(r.get("ende"))
    if ende and ende < TODAY():
        return 0.0
    beginn = parse_date(r.get("beginn"))
    if beginn and beginn > TODAY():
        return 0.0
    betrag = to_float(r.get(feld)) or 0.0
    anzahl = to_float(r.get("gehaelter_jahr")) or 12
    sonder = (to_float(r.get("sonder_netto_jahr")) or 0.0) if feld == "netto_monat" else 0.0
    return (betrag * anzahl + sonder) / 12


def restzahlung(r, calc):
    """Was bis zum Laufzeitende noch zu zahlen ist: Summe, Anzahl Zahlungen, ca. (= geschätzt ohne Beginn).
    None, wenn sich nichts berechnen lässt (kein Ende, kein Beitrag, einmalige Zahlung)."""
    ende = calc.get("ende")
    betrag = to_float(r.get("beitrag"))
    teiler = ZAHLWEISEN.get(r.get("zahlweise") or "monatlich", 1)
    today = TODAY()
    if not ende or not betrag or not teiler or r.get("status") not in ("aktiv", "gekündigt") or ende < today:
        return None
    beginn = parse_date(r.get("beginn"))
    if beginn:  # Zahlungstermine ab Vertragsbeginn im Rhythmus der Zahlweise
        anzahl, k = 0, 0
        while k < 2000:
            d = add_months(beginn, k * teiler)
            if d > ende:
                break
            if d >= today:
                anzahl += 1
            k += 1
        geschaetzt = False
    else:  # ohne Beginn: verbleibende Monate auf ganze Zahlungen aufrunden
        monate = (ende.year - today.year) * 12 + ende.month - today.month + (1 if ende.day >= today.day else 0)
        anzahl = max(0, -(-monate // teiler))
        geschaetzt = True
    return dict(summe=anzahl * betrag, anzahl=anzahl, ende=ende, geschaetzt=geschaetzt)


def ist_versicherung(v):
    return bool(v.get("sparte")) or v.get("kategorie") == "Versicherung"


def abgelaufen(r):
    """True, wenn ein befristeter Vertrag schon von selbst geendet hat (auch wenn der Status noch „aktiv“ ist)."""
    c = contract_dates(r)
    return bool(c["endet_selbst"] and c["ende"] and c["ende"] < TODAY())


def monatlich(r):
    """Laufende Kosten eines Vertrags pro Monat. Einmalige Zahlungen, abgelaufene Verträge und solche, die erst noch
    beginnen, zählen nicht."""
    if r.get("status") not in ("aktiv", "gekündigt"):
        return 0.0
    beginn = parse_date(r.get("beginn"))
    if (beginn and beginn > TODAY()) or abgelaufen(r):
        return 0.0
    if r.get("status") == "gekündigt":
        ende = parse_date(r.get("gekuendigt_zum"))
        if ende and ende < TODAY():
            return 0.0
    teiler = ZAHLWEISEN.get(r.get("zahlweise") or "monatlich", 1)
    betrag = to_float(r.get("beitrag")) or 0.0
    return betrag / teiler if teiler else 0.0


def fmt_date(d):
    if isinstance(d, str):
        d = parse_date(d)
    return d.strftime("%d.%m.%Y") if d else ""


def fmt_km(v, unit=" km"):
    if v in (None, ""):
        return ""
    try:
        return f"{int(round(float(v))):,}".replace(",", ".") + unit
    except (TypeError, ValueError):
        return str(v)


def fmt_money(v):
    f = to_float(v)
    if f is None:
        return ""
    return f"{f:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


# --------------------------------------------------------------------------
# Flask-App
# --------------------------------------------------------------------------
app = Flask(__name__)
app.secret_key = SESSION_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=dt.timedelta(hours=int(os.environ.get("SESSION_HOURS", "8"))),
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", "80")) * 1024 * 1024,
)


def proxy_netze(text):
    """TRUSTED_PROXY: eine oder mehrere Adressen bzw. Netze, mit Komma getrennt. Unlesbares wird gemeldet und gilt nicht."""
    out = []
    for teil in (text or "").split(","):
        if teil.strip():
            try:
                out.append(ipaddress.ip_network(teil.strip(), strict=False))
            except ValueError:
                print(f"[Proxy] TRUSTED_PROXY: „{teil.strip()}“ ist keine gültige Adresse und wird ignoriert.", flush=True)
    return out


class NurVomProxy:
    """Angaben zu Besucher-Adresse und HTTPS nur vom eingetragenen Reverse-Proxy übernehmen. Wer das Portal direkt
    aufruft, könnte sie sonst frei erfinden und so die Sperre nach Fehlversuchen umgehen."""
    def __init__(self, direkt, ueber_proxy, netze):
        self.direkt, self.ueber_proxy, self.netze = direkt, ueber_proxy, netze

    def __call__(self, environ, start_response):
        try:
            ip = ipaddress.ip_address(environ.get("REMOTE_ADDR") or "")
        except ValueError:
            ip = None
        ip = getattr(ip, "ipv4_mapped", None) or ip
        vom_proxy = ip is not None and any(ip in n for n in self.netze)
        return (self.ueber_proxy if vom_proxy else self.direkt)(environ, start_response)


TRUSTED_PROXY = os.environ.get("TRUSTED_PROXY", "").strip()
if TRUSTED_PROXY or os.environ.get("BEHIND_PROXY", "0") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix
    _ueber_proxy = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.wsgi_app = NurVomProxy(app.wsgi_app, _ueber_proxy, proxy_netze(TRUSTED_PROXY)) if TRUSTED_PROXY else _ueber_proxy

app.jinja_env.filters["date"] = fmt_date
app.jinja_env.filters["symbol"] = symbole.symbol
app.jinja_env.globals["MONATE_KURZ"] = [m[:3] for m in haushaltsbuch.MONATE]
app.jinja_env.filters["money"] = fmt_money
app.jinja_env.filters["intern"] = intern
URL_RE = re.compile(r"^https?://[^\s<>\"']+$", re.I)
app.jinja_env.filters["tage"] = lambda v: (parse_date(v) - TODAY()).days if parse_date(v) else 0
app.jinja_env.filters["safe_url"] = lambda v: v if v and URL_RE.match(str(v)) else ""  # nur http(s)-Links ausgeben


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("Content-Security-Policy", ("default-src 'self'; img-src 'self' data:; "
                                               "style-src 'self'; script-src 'self'; frame-ancestors 'none'"))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals.update(csrf_token=csrf_token, ENTITIES=ENTITIES, ROLES=ROLES,
                             COMPUTED_LABELS=COMPUTED_LABELS, APP_VERSION=APP_VERSION,
                             BELEG_ENTITIES=BELEG_ENTITIES,
                             ZAHLWEISEN=ZAHLWEISEN,
                             MODULES=MODULES, ENABLED_MODULES=ENABLED_MODULES, WARN_DAYS=WARN_DAYS, PRIVAT=PRIVAT,
                             BRAND_NAME=BRAND_NAME, BRAND_SUBTITLE=BRAND_SUBTITLE,
                             BRAND_THEME=BRAND_THEME if BRAND_THEME in ("dark", "light", "auto") else "auto")


MAX_BYTES_OHNE_ANMELDUNG = 256 * 1024  # reicht für Anmeldung und „Passwort vergessen“


def sitzung_gueltig():
    """Angemeldet, nicht abgemeldet und das Passwort ist noch dasselbe."""
    if "user" not in session:
        return False
    pwv = user_rights()["pwv"]
    if pwv is None or session.get("pwv", pwv) != pwv:
        return False
    return not (session.get("sid") and get_db().execute("SELECT 1 FROM abgemeldet WHERE sid=?",
                                                        (session["sid"],)).fetchone())


@app.before_request
def check_csrf():
    if request.method == "POST" and not request.path.startswith("/api/"):  # API: eigener Token
        # Erst die Anmeldung prüfen, dann den Inhalt annehmen: Sonst könnte jeder Fremde den Speicher füllen
        angemeldet = sitzung_gueltig()
        if not angemeldet:
            request.max_content_length = MAX_BYTES_OHNE_ANMELDUNG
        if request.endpoint == "backup_wiederherstellen":  # Komplett-Backups mit Fotos sind groß
            if not angemeldet:
                return redirect(url_for("login"))
            if not user_rights()["admin"] or (REQUIRE_2FA and not session.get("totp_ok")):
                abort(403)
            request.max_content_length = WIEDERHERSTELLEN_MAX_MB * 1024 * 1024
        token = request.form.get("csrf") or request.headers.get("X-CSRF")
        if not token or token != session.get("csrf"):
            abort(400, "Ungültiges Formular-Token – bitte Seite neu laden.")


# --------------------------------------------------------------------------
# Rechte je Modul: "" = kein Zugriff, "lesen", "bearbeiten"; Admin darf alles
# --------------------------------------------------------------------------
PERM_MODULES = [m for m in INSTALLED_MODULES]  # auch ausgeschaltete – damit Rechte beim Speichern erhalten bleiben
PERM_LABELS = {"core": "Haushalt (Haushaltsmitglieder)", "konten": "Konten & Karten", "vertraege": "Verträge & Fristen",
               "einkommen": "Arbeit & Einkommen (Gehälter)", "versicherungen": "Versicherungen & Schadenfälle",
               "immobilien": "Immobilien (Mieten, Kosten, Darlehen)", "kfz": "KFZ (Fahrzeuge, Werkstatt, Tankbuch)",
               "rechnungen": "Rechnungen (Garantie, Steuer)",
               "altersvorsorge": "Altersvorsorge (Renten, Depots)",
               "haushaltsbuch": "Haushaltsbuch (Kontoumsätze, Budgets)",
               "notfall": "Notfallordner"}


def _rights_from_row(row):
    if row is None:
        return dict(admin=False, mods={}, person_id=None, pwv=None, totp=False)
    if row["role"] == "admin":
        return dict(admin=True, mods={m: 2 for m in MODULES}, person_id=row["person_id"], pwv=_pw_version(row),
                    totp=bool(row["totp_enabled"]))
    if row["rechte"]:
        try:
            raw = json.loads(row["rechte"])
        except ValueError:
            raw = {}
        mods = {m: LEVELS.get(v, 0) for m, v in raw.items()}
    else:  # Benutzer aus Versionen vor 3.2: bisherige Rolle gilt für alle Module
        lvl = 2 if row["role"] == "editor" else 1
        mods = {m: lvl for m in MODULES}
    return dict(admin=False, mods=mods, person_id=row["person_id"], pwv=_pw_version(row),
                totp=bool(row["totp_enabled"]))


def user_rights():
    if "_rights" not in g:
        row = get_db().execute("SELECT * FROM users WHERE id=?", (session.get("uid"),)).fetchone() \
            if session.get("uid") else None
        g._rights = _rights_from_row(row)
    return g._rights


def mod_level(module):
    if module not in ENABLED_MODULES:
        return 0
    return user_rights()["mods"].get(module, 0)


def current_uid():
    """Angemeldeter Benutzer – oder der Benutzer, für den gerade Mails/Kalender erzeugt werden."""
    return g.get("_uid") if "_uid" in g else session.get("uid")


def fremd_privat(row):
    """True, wenn der Eintrag „nur für mich“ ist und jemand anderem gehört."""
    return bool(row) and row.get("sichtbarkeit") == PRIVAT and row.get("owner_id") != current_uid()


def entity_level(entity):
    return mod_level(ALL_ENTITIES[entity]["module"])


def row_level(entity, row):
    if fremd_privat(row):
        return 0
    return mod_level(ALL_ENTITIES[entity]["module"])


def need(entity, level, row=None):
    if (row_level(entity, row) if row is not None else entity_level(entity)) < level:
        abort(403)


def perm(target, level=1):
    """Für Templates: perm('vertraege'), perm('termine', 2)."""
    if target in ALL_ENTITIES:
        return target in ENTITIES and entity_level(target) >= level
    return mod_level(target) >= level


def current_role():
    return session.get("role")


def login_required(min_role="viewer"):
    order = {"viewer": 0, "editor": 1, "admin": 2}

    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if "user" not in session:
                return redirect(url_for("login", next=request.path))
            pwv = user_rights()["pwv"]
            if "pwv" not in session and pwv:  # Sitzung aus älterer Version: einmalig übernehmen
                session["pwv"] = pwv
            if "sid" not in session:  # Sitzung aus älterer Version: Kennung zum Abmelden nachtragen
                session["sid"] = secrets.token_hex(16)
            if pwv == session.get("pwv") and not sitzung_gueltig():  # in diesem Browser schon abgemeldet
                session.clear()
                return redirect(url_for("login", next=request.path))
            if pwv is None or session.get("pwv") != pwv:  # Benutzer gelöscht oder Passwort geändert
                session.clear()
                flash("Bitte erneut anmelden – das Passwort wurde geändert oder der Zugang entfernt.", "error")
                return redirect(url_for("login", next=request.path))
            if min_role == "admin" and not user_rights()["admin"]:
                abort(403)
            if REQUIRE_2FA and not session.get("totp_ok") and request.endpoint not in ("account", "totp_start",
                                                                                         "totp_confirm"):
                if user_rights()["totp"]:  # auf einem anderen Gerät eingerichtet: hier mit Code neu anmelden
                    session.clear()
                    flash("Bitte mit dem Code aus deiner Authenticator-App neu anmelden.", "info")
                    return redirect(url_for("login", next=request.path))
                flash("Bitte zuerst die Zwei-Faktor-Anmeldung einrichten – sie ist für alle Benutzer vorgeschrieben.",
                      "error")
                return redirect(url_for("account"))
            return fn(*a, **kw)
        return wrapper
    return deco


@app.context_processor
def inject_user():
    return dict(current_user=session.get("user"), current_role=current_role(), can_edit=False,
                PAPERLESS_PUBLIC_URL=PAPERLESS_PUBLIC_URL, PAPERLESS_API=bool(PAPERLESS_URL and PAPERLESS_TOKEN),
                is_admin=user_rights()["admin"] if session.get("user") else False, perm=perm)


# --------------------------------------------------------------------------
# Daten laden und anreichern
# --------------------------------------------------------------------------
def display_name(entity, row, fm=None):
    ent = ALL_ENTITIES[entity]
    if fm is None:
        fm = {f["name"]: f for f in ent["fields"]}
    parts = []
    for f in ent["display"]:
        v = row.get(f)
        if v in (None, ""):
            continue
        t = fm.get(f, {}).get("type")
        parts.append(fmt_date(v) if t == "date" else str(v))
    return ent["display_sep"].join(parts) if parts else f"#{row['id']}"


def load_all(entity):
    """Alle Datensätze einer Tabelle – ohne die privaten Einträge anderer Benutzer."""
    return [r for r in (dict(x) for x in get_db().execute(f"SELECT * FROM {entity}")) if not fremd_privat(r)]


def build_context():
    """Lädt alle Tabellen einmal und berechnet Querverweise (für Haushaltsgrößen ideal).
    data enthält nur Bereiche mit Leserecht. names und by_id kennen auch die übrigen, damit verknüpfte Einträge ihren
    Namen zeigen – daraus nie Beträge oder andere Angaben anzeigen, ohne das Recht zu prüfen."""
    data = {e: load_all(e) for e in ENTITIES}
    belege = {}
    for b in get_db().execute("SELECT entity, entity_id, COUNT(*) FROM belege GROUP BY entity, entity_id"):
        belege[(b[0], b[1])] = b[2]
    for e in BELEG_ENTITIES:
        for r in data.get(e, []):
            r["_belege_n"] = belege.get((e, r["id"]), 0)
    bilder = {}
    for b in get_db().execute("SELECT entity, entity_id, COUNT(*) FROM bilder GROUP BY entity, entity_id"):
        bilder[(b[0], b[1])] = b[2]
    for e in BILD_ENTITIES:
        for r in data.get(e, []):
            r["_bilder_n"] = bilder.get((e, r["id"]), 0)
    names = {}
    for e, rows in data.items():
        fm = {f["name"]: f for f in ALL_ENTITIES[e]["fields"]}
        names[e] = {r["id"]: display_name(e, r, fm) for r in rows}
    by_id = {e: {r["id"]: r for r in rows} for e, rows in data.items()}
    for r in data.get("vertraege", []):
        r["_calc"] = contract_dates(r)
        r["_monat"] = monatlich(r)
    for e in data.get("einkommen", []):
        e["_monat"] = einkommen_monat(e)
        e["_brutto"] = einkommen_monat(e, "brutto_monat")
    # Ab hier nur noch Bereiche, die der Benutzer sehen darf: Sonst stünden z. B. Gehälter als Summe beim Konto
    data = {e: rows if entity_level(e) >= 1 else [] for e, rows in data.items()}
    for k in data.get("konten", []):
        ein = [e for e in data.get("einkommen", []) if e.get("konto_id") == k["id"] and e["_monat"]]
        k["_ein"], k["_ein_monat"] = ein, sum(e["_monat"] for e in ein)
        abb = [v for v in data.get("vertraege", []) if v.get("konto_id") == k["id"] and v["_monat"]]
        k["_abb"] = sorted(abb, key=lambda v: -v["_monat"])
        k["_abb_monat"] = sum(v["_monat"] for v in abb)
        k["_gebuehr_monat"] = 0.0 if k.get("status") == "aufgelöst" else monatlich(
            dict(status="aktiv", beitrag=k.get("gebuehr"), zahlweise=k.get("gebuehr_zahlweise")))
    for _m, fn in _hook("anreichern"):
        fn((data, names, by_id))
    return data, names, by_id


def notfall_stand():
    """Wann der Notfallordner zuletzt geprüft wurde und wann wieder: dict(am, von, naechste)."""
    werte = dict(get_db().execute("SELECT key, value FROM portal_settings WHERE key IN "
                                  "('notfall_start', 'notfall_geprueft', 'notfall_geprueft_von')"))
    am = parse_date(werte.get("notfall_geprueft"))
    start = parse_date(werte.get("notfall_start")) or TODAY()
    return dict(am=am, von=werte.get("notfall_geprueft_von") or "",
                naechste=add_months(am, 12) if am else start + dt.timedelta(days=30))


def all_deadlines(ctx, modul=None):
    """Alle Fristen aller aktiven Module in einer Liste.
    Felder: datum, tage, titel, art, modul, bezug (Name), bezug_entity, bezug_id, link_entity, link_id, hinweis,
    pfad (nur wenn die Frist zu einer Seite statt zu einem Eintrag gehört)"""
    data, names, _ = ctx
    today = TODAY()
    out = []

    def add(**kw):
        d = kw.get("datum")
        kw["tage"] = (d - today).days if d else None
        kw.setdefault("hinweis", None)
        out.append(kw)
    if "vertraege" in ENABLED_MODULES and modul in (None, "vertraege"):
        for v in data.get("vertraege", []):
            c = v["_calc"]
            base = dict(modul="vertraege", bezug=names["vertraege"].get(v["id"], ""), bezug_entity="vertraege",
                        bezug_id=v["id"], link_entity="vertraege", link_id=v["id"])
            if v.get("status") == "aktiv" and c["kuendigen_bis"]:
                add(datum=c["kuendigen_bis"], titel=f"Letzter Kündigungstag (Laufzeit bis {fmt_date(c['ende'])})",
                    art="Kündigung", **base)
            elif v.get("status") == "aktiv" and c["endet_selbst"] and c["ende"] and c["ende"] >= today:
                add(datum=c["ende"], titel="Vertrag endet", art="Vertragsende", **base)
            elif v.get("status") == "gekündigt" and c["ende"] and c["ende"] >= today:
                add(datum=c["ende"], titel="Vertrag endet (gekündigt)", art="Vertragsende", **base)
    if "einkommen" in ENABLED_MODULES and modul in (None, "einkommen"):
        for e in data.get("einkommen", []):
            if e.get("status") == "beendet":
                continue
            base = dict(modul="einkommen", bezug=names["einkommen"].get(e["id"], ""), bezug_entity="einkommen",
                        bezug_id=e["id"], link_entity="einkommen", link_id=e["id"])
            wer = names.get("personen", {}).get(e.get("person_id"), "")
            for feld, titel in (("probezeit_bis", "Probezeit endet"), ("befristet_bis", "Befristung endet"),
                                ("ende", "Arbeitsverhältnis endet")):
                d = parse_date(e.get(feld))
                if d and d >= today - dt.timedelta(days=30):
                    add(datum=d, titel=titel + (f" ({wer})" if wer else ""), art="Arbeit", **base)
    if "versicherungen" in ENABLED_MODULES and modul in (None, "versicherungen"):
        for sch in data.get("schaeden", []):
            d = parse_date(sch.get("wiedervorlage"))
            if d and sch.get("status") in SCHADEN_OFFEN:
                add(datum=d, titel=f"Schaden nachfassen: {sch.get('titel') or ''}", art="Schaden",
                    modul="versicherungen", bezug=names.get("vertraege", {}).get(sch.get("vertrag_id"), ""),
                    bezug_entity="vertraege", bezug_id=sch.get("vertrag_id"), link_entity="schaeden",
                    link_id=sch["id"])
    if "konten" in ENABLED_MODULES and modul in (None, "konten"):
        for k in data.get("konten", []):
            d = parse_date(k.get("karte_gueltig_bis"))
            if d and k.get("status") != "aufgelöst":
                add(datum=d, titel="Karte läuft ab",
                    art="Karte", modul="konten", bezug=names["konten"].get(k["id"], ""), bezug_entity="konten",
                    bezug_id=k["id"], link_entity="konten", link_id=k["id"])
    if "vertraege" in ENABLED_MODULES and modul in (None, "vertraege"):
        for t in data.get("termine", []):
            d = parse_date(t.get("datum"))
            if t.get("status") == "erledigt" or not d:
                continue
            if t.get("vertrag_id") in names.get("vertraege", {}):
                bezug, be, bi = names["vertraege"][t["vertrag_id"]], "vertraege", t["vertrag_id"]
            elif t.get("immobilie_id") in names.get("immobilien", {}):
                bezug, be, bi = names["immobilien"][t["immobilie_id"]], "immobilien", t["immobilie_id"]
            elif t.get("fahrzeug_id") in names.get("fahrzeuge", {}):
                bezug, be, bi = names["fahrzeuge"][t["fahrzeug_id"]], "fahrzeuge", t["fahrzeug_id"]
            elif t.get("person_id") in names.get("personen", {}):
                bezug, be, bi = names["personen"][t["person_id"]], "personen", t["person_id"]
            else:
                bezug, be, bi = "", None, None
            add(datum=d, titel=t.get("titel") or "Termin", art=t.get("kategorie") or "Termin", modul="vertraege",
                bezug=bezug, bezug_entity=be, bezug_id=bi, link_entity="termine", link_id=t["id"],
                hinweis=("alle " + str(t["wiederholung_monate"]) + " Monate") if to_int(t.get("wiederholung_monate"), 0)
                else None)
    if modul in (None, "notfall") and mod_level("notfall") >= 1:
        add(datum=notfall_stand()["naechste"], titel="Notfallordner prüfen und neu drucken", art="Notfallordner",
            modul="notfall", bezug="", bezug_entity=None, bezug_id=None, link_entity="notfallordner", link_id=0,
            pfad="/notfallordner", hinweis="einmal im Jahr")
    for m, fn in _hook("fristen"):
        if m.MODUL in ENABLED_MODULES and modul in (None, m.MODUL):
            fn(ctx, add)
    out.sort(key=lambda x: (x["datum"] is None, x["datum"] or dt.date.max))
    return out


def filter_ctx(ctx, sel=None, rechte=True):
    """Datensätze auf die Rechte des Benutzers einschränken (private Einträge sind schon ausgefiltert)."""
    if not rechte:
        return ctx
    data = {e: (rows if mod_level(ALL_ENTITIES[e]["module"]) >= 1 else []) for e, rows in ctx[0].items()}
    return data, ctx[1], ctx[2]


def visible(entity, row, ctx=None, sel=None):
    return row_level(entity, row) >= 1


def _index(ctx, entity, col):
    """Datensätze einer Tabelle nach einem Feld gruppiert – einmal pro Seitenaufruf statt für jede Zeile neu suchen."""
    cache = g.setdefault("_index", {})
    hit = cache.get((entity, col))
    if hit is None or hit[0] is not ctx[0]:
        idx = {}
        for r in ctx[0].get(entity, []):
            idx.setdefault(r.get(col), []).append(r)
        hit = cache[(entity, col)] = (ctx[0], idx)
    return hit[1]


def computed_value(entity, row, col, ctx):
    data, names, by_id = ctx
    if col == "_vertraege":
        return ", ".join(names["vertraege"][v["id"]] for v in _index(ctx, "vertraege", "person_id").get(row["id"], [])
                         if v.get("status") != "beendet")
    if col == "_monatlich":
        m = row.get("_monat") or 0
        return fmt_money(m) if m else ""
    if col == "_bilder":
        n = row.get("_bilder_n", 0)
        return f"📷 {n}" if n else ""
    if col == "_belege":
        n = row.get("_belege_n", 0)
        return f"📎 {n}" if n else ""
    if col == "_ende":
        return fmt_date(row["_calc"]["ende"])
    if col == "_kuendigen_bis":
        return fmt_date(row["_calc"]["kuendigen_bis"])
    if col in ("_netto", "_eingaenge"):
        m = row.get("_monat" if col == "_netto" else "_ein_monat") or 0
        return fmt_money(m) if m else ""
    if col == "_einnahmen":
        m = sum(e["_monat"] for e in data.get("einkommen", []) if e.get("person_id") == row["id"])
        return fmt_money(m) if m else ""
    if col == "_abbuchungen":
        m = row.get("_abb_monat") or 0
        return fmt_money(m) if m else ""
    if col == "_anzahl_abb":
        return len(row.get("_abb") or []) or ""
    if col == "_konten":
        return ", ".join(names["konten"][k["id"]] for k in data.get("konten", [])
                         if row["id"] in (k.get("person_id"), k.get("person2_id")) and k.get("status") != "aufgelöst")
    if col == "_wiederholung":
        m = to_int(row.get("wiederholung_monate"), 0)
        return {0: "", 1: "monatlich", 3: "vierteljährlich", 6: "halbjährlich", 12: "jährlich"}.get(
            m, f"alle {m} Monate")
    for _m, fn in _hook("computed"):
        v = fn(entity, row, col, ctx)
        if v is not None:
            return v
    return ""


def cell_value(entity, row, col, ctx):
    if col.startswith("_"):
        return computed_value(entity, row, col, ctx)
    f = field_map(entity)[col]
    v = row.get(col)
    if f["type"] == "ref":
        return ctx[1][f["ref"]].get(v, "")
    if f["type"] == "date":
        return fmt_date(v)
    if f["type"] == "money":
        return fmt_money(v)
    if f.get("km") and v not in (None, ""):
        return fmt_km(v)
    if f["type"] == "number" and v not in (None, ""):
        return str(v).replace(".", ",")
    if f["type"] == "secret":
        return "••••" if v else ""
    if col == "sichtbarkeit" and v == PRIVAT:
        return "🔒 nur für mich"
    return v if v is not None else ""


def row_class(entity, row):
    for _m, fn in _hook("row_class"):
        rc = fn(entity, row)
        if rc is not None:
            return rc
    if entity == "schaeden":
        return "warn" if row.get("status") in SCHADEN_OFFEN else "muted"
    if entity == "einkommen":
        return "muted" if row.get("status") == "beendet" or not row.get("_monat") else ""
    if entity == "konten":
        if row.get("status") == "aufgelöst":
            return "muted"
        d = parse_date(row.get("karte_gueltig_bis"))
        if d:
            t = (d - TODAY()).days
            return "danger" if t < 0 else ("warn" if t <= WARN_DAYS else "")
        return ""
    if entity == "vertraege":
        c = row["_calc"]
        if c["hinweis"] == "beendet" or (c["endet_selbst"] and c["tage"] is not None and c["tage"] < 0):
            return "muted"
        if c["tage"] is not None and row.get("status") in ("aktiv", "gekündigt"):
            if c["tage"] < 0:
                return "danger"
            if c["tage"] <= WARN_DAYS:
                return "warn"
        return ""
    if entity == "termine":
        if row.get("status") == "erledigt":
            return "muted"
        d = parse_date(row.get("datum"))
        if d:
            t = (d - TODAY()).days
            return "danger" if t < 0 else ("warn" if t <= WARN_DAYS else "")
    return ""


def ref_options(entity, ctx):
    return sorted(ctx[1][entity].items(), key=lambda kv: kv[1].lower())


def suggestions(entity):
    """Vorschläge beim Tippen – ohne Werte aus privaten Einträgen anderer."""
    out = {}
    rows = load_all(entity)
    for f in ENTITIES[entity]["fields"]:
        if f.get("suggest"):
            out[f["name"]] = sorted({r[f["name"]] for r in rows if r.get(f["name"])})
    return out


# --------------------------------------------------------------------------
# Login
# --------------------------------------------------------------------------
FAILED = {}  # Fehlversuche: Schlüssel -> (Anzahl, Zeitpunkt des letzten Versuchs)
SPERREN = {"ip": (5, 300), "user": (10, 900)}  # 5 Fehler je IP -> 5 Min., 10 Fehler je Benutzername -> 15 Min.
_DUMMY_HASH = generate_password_hash("kein-benutzer")


def _sperr_keys(username):
    return [("ip", client_ip()), ("user", (username or "").strip().lower())]


def _gesperrt(keys):
    now = time.time()
    for k in keys:
        fails, last = FAILED.get(k, (0, 0))
        anzahl, sekunden = SPERREN[k[0]]
        if fails >= anzahl and now - last < sekunden:
            return True
    return False


def _fehlversuch(keys):
    now = time.time()
    if len(FAILED) > 5000:  # Speicher begrenzen: abgelaufene Einträge entfernen
        for k in [k for k, (_, last) in FAILED.items() if now - last > 900]:
            FAILED.pop(k, None)
    for k in keys:
        fails, last = FAILED.get(k, (0, 0))
        FAILED[k] = ((fails if now - last < SPERREN[k[0]][1] else 0) + 1, now)


def _pw_version(row):
    """Kurzer Fingerabdruck des Passworts: Ändert sich das Passwort, werden alte Sitzungen ungültig."""
    return hashlib.sha256(row["password"].encode()).hexdigest()[:16] if row else None


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        keys = _sperr_keys(u)
        if _gesperrt(keys):
            flash("Zu viele Fehlversuche – bitte einige Minuten warten.", "error")
            return render_template("login.html"), 429
        row = get_db().execute("SELECT * FROM users WHERE username = ?", (u,)).fetchone()
        # Auch bei unbekanntem Namen ein Passwort prüfen, damit die Antwortzeit nichts verrät
        pw_ok = check_password_hash(row["password"] if row else _DUMMY_HASH, p)
        if row and pw_ok:
            nxt = request.args.get("next", "")
            if row["totp_enabled"]:  # Fehlversuche erst nach dem richtigen Code vergessen, sonst ließe er sich erraten
                session.clear()
                session.update(pending_uid=row["id"], pending_ts=time.time(), pending_next=nxt,
                               csrf=secrets.token_hex(16))
                return redirect(url_for("login_2fa"))
            for k in keys:
                FAILED.pop(k, None)
            return _finish_login(row, nxt, totp_ok=False)
        _fehlversuch(keys)
        audit("Login fehlgeschlagen", detail=u)
        flash("Benutzername oder Passwort falsch.", "error")
    return render_template("login.html")


def _finish_login(row, nxt, totp_ok):
    session.clear()
    session.permanent = True
    session.update(user=row["username"], role=row["role"], uid=row["id"], csrf=secrets.token_hex(16),
                   totp_ok=totp_ok, pwv=_pw_version(row), sid=secrets.token_hex(16))
    audit("Login" + (" (2FA)" if totp_ok else ""))
    return redirect(intern(nxt) or url_for("dashboard"))


# --------------------------------------------------------------------------
# Zwei-Faktor-Anmeldung (TOTP, RFC 6238) – kompatibel mit allen Authenticator-Apps
# --------------------------------------------------------------------------
def _hotp(secret_b32, counter):
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000:06d}"


def totp_check(secret_b32, code, last_counter=None):
    """Gibt den verwendeten Zähler zurück (Schutz vor Wiederverwendung) oder None."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != 6:
        return None
    now = int(time.time() // 30)
    for c in (now - 1, now, now + 1):
        if (last_counter is None or c > last_counter) and hmac.compare_digest(_hotp(secret_b32, c), code):
            return c
    return None


def _recovery_hash(code):
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def _new_recovery_codes():
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(10)]
    return codes, json.dumps([_recovery_hash(c) for c in codes])


def _qr_data_uri(text):
    try:
        import segno
        return segno.make(text, error="m").svg_data_uri(scale=5, border=2, dark="#000000", light="#ffffff")
    except Exception:  # Paket fehlt -> nur manuelle Eingabe
        return None


@app.route("/login/2fa", methods=["GET", "POST"])
def login_2fa():
    uid = session.get("pending_uid")
    if not uid or time.time() - session.get("pending_ts", 0) > 300:
        session.clear()
        flash("Bitte erneut anmelden.", "error")
        return redirect(url_for("login"))
    if request.method == "POST":
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        keys = _sperr_keys(row["username"] if row else "")
        if _gesperrt(keys):
            flash("Zu viele Fehlversuche – bitte einige Minuten warten.", "error")
            return render_template("login_2fa.html"), 429
        code = request.form.get("code", "").strip()
        ok = False
        if row:
            c = totp_check(decrypt(row["totp_secret"]), code, row["totp_last"])
            if c is not None:
                db.execute("UPDATE users SET totp_last=? WHERE id=?", (c, uid))
                ok = True
            elif "-" in code or len(code) > 6:
                hashes = json.loads(row["recovery"] or "[]")
                h = _recovery_hash(code)
                if h in hashes:
                    hashes.remove(h)
                    db.execute("UPDATE users SET recovery=? WHERE id=?", (json.dumps(hashes), uid))
                    ok = True
                    flash(f"Wiederherstellungscode verwendet – noch {len(hashes)} übrig.", "ok")
            db.commit()
        if ok:
            for k in keys:
                FAILED.pop(k, None)
            return _finish_login(row, session.get("pending_next", ""), totp_ok=True)
        _fehlversuch(keys)
        audit("2FA fehlgeschlagen", detail=row["username"] if row else "")
        flash("Code ungültig.", "error")
    return render_template("login_2fa.html")


@app.route("/konto/2fa/start", methods=["POST"])
@login_required()
def totp_start():
    row = get_db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if not check_password_hash(row["password"], request.form.get("password", "")):
        flash("Passwort ist falsch.", "error")
        return redirect(url_for("account") + "#zwei-faktor")
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    session["totp_neu"] = secret  # steht nur nach richtigem Passwort hier; das bisherige Handy gilt bis zum Bestätigen
    return redirect(url_for("account") + "#zwei-faktor")


@app.route("/konto/2fa/bestaetigen", methods=["POST"])
@login_required()
def totp_confirm():
    secret = session.get("totp_neu")
    if not secret:
        return redirect(url_for("account"))
    c = totp_check(secret, request.form.get("code", ""))
    if c is None:
        flash("Der Code passt nicht. Uhrzeit am Handy prüfen und den aktuellen Code eingeben.", "error")
        return redirect(url_for("account") + "#zwei-faktor")
    codes, hashes = _new_recovery_codes()
    db = get_db()
    db.execute("UPDATE users SET totp_secret=?, totp_enabled=1, totp_last=?, recovery=? WHERE id=?",
               (encrypt(secret), c, hashes, session["uid"]))
    db.commit()
    session.pop("totp_neu", None)
    session["totp_ok"] = True
    audit("2FA aktiviert")
    return render_template("account.html", recovery_codes=codes, totp_enabled=True)


@app.route("/konto/2fa/<action>", methods=["POST"])
@login_required()
def totp_manage(action):
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if not check_password_hash(row["password"], request.form.get("password", "")):
        flash("Passwort ist falsch.", "error")
        return redirect(url_for("account") + "#zwei-faktor")
    if action == "deaktivieren":
        if REQUIRE_2FA:
            flash("Die Zwei-Faktor-Anmeldung ist vorgeschrieben und kann nicht abgeschaltet werden.", "error")
        else:
            db.execute("UPDATE users SET totp_enabled=0, totp_secret=NULL, recovery=NULL WHERE id=?", (row["id"],))
            db.commit()
            session["totp_ok"] = False
            audit("2FA deaktiviert")
            flash("Zwei-Faktor-Anmeldung deaktiviert.", "ok")
    elif action == "codes":
        codes, hashes = _new_recovery_codes()
        db.execute("UPDATE users SET recovery=? WHERE id=?", (hashes, row["id"]))
        db.commit()
        audit("2FA-Wiederherstellungscodes neu erzeugt")
        return render_template("account.html", recovery_codes=codes, totp_enabled=True)
    return redirect(url_for("account") + "#zwei-faktor")


@app.route("/logout", methods=["POST"])
def logout():
    if session.get("user"):
        audit("Logout")
        if session.get("sid"):  # auch eine vorher kopierte Anmeldung gilt danach nicht mehr
            db, jetzt = get_db(), time.time()
            db.execute("DELETE FROM abgemeldet WHERE ts < ?",
                       (jetzt - app.config["PERMANENT_SESSION_LIFETIME"].total_seconds() - 3600,))
            db.execute("INSERT OR IGNORE INTO abgemeldet (sid, ts) VALUES (?, ?)", (session["sid"], jetzt))
            db.commit()
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Dashboard und Suche
# --------------------------------------------------------------------------
def bilanz_posten(ctx, im=None, kz=None):
    """Alle monatlichen Einnahmen und festen Ausgaben als Posten mit Zuordnung zu Personen.

    Zuordnung: Einkommen → Person; Verträge → Vertragsinhaber, sonst Inhaber des Abbuchungskontos, sonst Halter des
    Fahrzeugs bzw. Eigentümer der Immobilie. Gehört ein Posten zwei Personen (Gemeinschaftskonto) oder niemandem,
    ist er eine gemeinsame Haushaltsausgabe. Eigene „nur für mich“-Einträge ohne Person zählen zur eigenen Person."""
    data = ctx[0]
    konten = {k["id"]: k for k in data.get("konten", [])}
    immos = {o["id"]: o for o in data.get("immobilien", [])}
    autos = {f["id"]: f for f in data.get("fahrzeuge", [])}

    def konto_pers(kid):
        k = konten.get(kid)
        return {p for p in ((k or {}).get("person_id"), (k or {}).get("person2_id")) if p}

    def pers(row, *fallback):
        if row.get("person_id"):
            return {row["person_id"]}
        for f in fallback:
            p = f() if callable(f) else f
            if p:
                return p
        return set()

    def immo_pers(iid):
        return {immos[iid]["person_id"]} if immos.get(iid, {}).get("person_id") else set()

    out = []

    def dazu(art, entity, row, betrag, personen, name):
        if not betrag:
            return
        if not personen and row.get("sichtbarkeit") == PRIVAT and row.get("owner_id") == current_uid():
            personen = {"ich"}
        out.append(dict(art=art, entity=entity, id=row["id"], betrag=betrag, personen=personen, name=name))
    for e in data.get("einkommen", []):
        dazu("ein", "einkommen", e, e["_monat"], pers(e, lambda: konto_pers(e.get("konto_id"))),
             e.get("arbeitgeber") or e.get("art") or "Einkommen")
    for v in data.get("vertraege", []):
        if v.get("status") in ("aktiv", "gekündigt"):
            dazu("aus", "vertraege", v, v["_monat"],
                 pers(v, lambda: konto_pers(v.get("konto_id")),
                      lambda: {autos[v["fahrzeug_id"]]["person_id"]} if autos.get(v.get("fahrzeug_id"), {}).get(
                          "person_id") else set(),
                      lambda: immo_pers(v.get("immobilie_id"))), v.get("bezeichnung") or "Vertrag")
    for k in data.get("konten", []):
        dazu("aus", "konten", k, k.get("_gebuehr_monat") or 0, konto_pers(k["id"]), k.get("bezeichnung") or "Konto")
    if im:
        for mv in data.get("mietverhaeltnisse", []):
            p = immo_pers(mv.get("immobilie_id")) or konto_pers(mv.get("konto_id"))
            if mv.get("_einnahme"):
                dazu("ein", "mietverhaeltnisse", mv, mv["_monat"], p, "Mieteinnahmen")
            elif mv.get("_rolle") == immobilien.GEMIETET:
                dazu("aus", "mietverhaeltnisse", mv, mv["_monat"], p, "Miete")
        for d in data.get("darlehen", []):
            dazu("aus", "darlehen", d, d["_monat"], konto_pers(d.get("konto_id")) or immo_pers(d.get("immobilie_id")),
                 "Darlehen")
        for iid, betrag in im.get("kosten_je", {}).items():
            dazu("aus", "immobilien", immos[iid], betrag, immo_pers(iid), "Hauskosten (Ø)")
    for r in data.get("vorsorge", []):  # Sparplan o. Ä. ohne verknüpften Vertrag
        dazu("aus", "vorsorge", r, r.get("_eigener_beitrag") or 0, pers(r), r.get("bezeichnung") or "Vorsorge")
    if kz:
        for f in autos.values():
            if f.get("status") == "aktiv":
                dazu("aus", "fahrzeuge", f, f["_steuer_monat"] + f["_laufend_monat"],
                     {f["person_id"]} if f.get("person_id") else set(), "Fahrzeug")
    return out


def _uebersicht_ansicht():
    """„meine“ (Standard) oder „haushalt“ – pro Benutzer gemerkt."""
    db, uid = get_db(), current_uid()
    key = f"uebersicht_ansicht:{uid}"
    wahl = request.args.get("ansicht")
    if wahl in ("meine", "haushalt"):
        db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, wahl))
        db.commit()
        return wahl
    row = db.execute("SELECT value FROM portal_settings WHERE key=?", (key,)).fetchone()
    return row[0] if row and row[0] in ("meine", "haushalt") else "meine"


@app.route("/")
@login_required()
def dashboard():
    ctx = filter_ctx(build_context())
    data, names, by_id = ctx
    fristen = [x for x in all_deadlines(ctx) if x["tage"] is not None and x["tage"] <= WARN_DAYS]
    meine_person = get_db().execute("SELECT person_id FROM users WHERE id=?", (current_uid(),)).fetchone()
    meine_person = meine_person[0] if meine_person and meine_person[0] in names.get("personen", {}) else None
    ansicht = _uebersicht_ansicht()
    ohne_person = ansicht == "meine" and not meine_person
    if ohne_person:
        ansicht = "haushalt"
    im = immobilien.summen(ctx) if perm("immobilien") else None
    kz = kfz.summen(ctx) if perm("kfz") else None
    posten = bilanz_posten(ctx, im, kz)
    for x in posten:
        x["personen"] = {meine_person if p == "ich" else p for p in x["personen"]} - {None}

    def ist_meins(x):
        return x["personen"] == {meine_person}
    meine_vertraege = {x["id"] for x in posten if x["entity"] == "vertraege" and ist_meins(x)}
    vt = None
    if perm("vertraege"):
        alle = [v for v in data.get("vertraege", []) if v.get("status") in ("aktiv", "gekündigt")]
        aktiv = [v for v in alle if ansicht == "haushalt" or v["id"] in meine_vertraege]
        kat = {}
        for v in aktiv:
            k = v.get("kategorie") or "Sonstiges"
            n, m = kat.get(k, (0, 0.0))
            kat[k] = (n + 1, m + v["_monat"])
        monat = sum(v["_monat"] for v in aktiv)
        privat = sum(v["_monat"] for v in aktiv if v.get("sichtbarkeit") == PRIVAT)
        meine_konten = {k["id"] for k in data.get("konten", [])
                        if {k.get("person_id"), k.get("person2_id")} - {None} == {meine_person}}
        vt = dict(
            anzahl=len(aktiv), monat=monat, jahr=monat * 12, privat=privat,
            kuendbar=sum(1 for x in fristen if x["art"] == "Kündigung"),
            termine=sum(1 for x in fristen if x["link_entity"] == "termine"),
            kategorien=sorted(kat.items(), key=lambda kv: -kv[1][1]),
            teuerste=sorted((v for v in aktiv if v["_monat"]), key=lambda v: -v["_monat"])[:5],
            ohne_laufzeit=[v for v in alle if v.get("status") == "aktiv" and not v["_calc"]["ende"]],
            ohne_beitrag=[v for v in alle if to_float(v.get("beitrag")) is None],
            ohne_beleg=[v for v in alle if not v.get("_belege_n")] if PAPERLESS_URL else [],
            ohne_konto=sum(1 for v in alle if v["_monat"] and v.get("konto_id") not in names.get("konten", {})),
            konten=sorted((k for k in data.get("konten", []) if k.get("_abb_monat")
                           and (ansicht == "haushalt" or k["id"] in meine_konten)), key=lambda k: -k["_abb_monat"]),
        )
    ek = None
    if perm("einkommen"):
        def summe(art, wahl):
            return sum(x["betrag"] for x in posten if x["art"] == art and wahl(x))
        alle_x = lambda x: True  # noqa: E731
        wahl = alle_x if ansicht == "haushalt" else ist_meins
        ein, aus = summe("ein", wahl), summe("aus", wahl)
        quellen = [e for e in data.get("einkommen", []) if e["_monat"]
                   and (ansicht == "haushalt" or e.get("person_id") == meine_person)]
        # Aufteilung je Person (nur Haushaltsansicht): eigene Einnahmen und Ausgaben, dazu „gemeinsam“
        je_person = []
        for pid, pname in sorted(names.get("personen", {}).items(), key=lambda kv: kv[1].lower()):
            pe = summe("ein", lambda x: x["personen"] == {pid})
            pa = summe("aus", lambda x: x["personen"] == {pid})
            if pe or pa:
                je_person.append(dict(name=pname, ein=pe, aus=pa, rest=pe - pa, ich=pid == meine_person))
        gem_ein = summe("ein", lambda x: len(x["personen"]) != 1)
        gem_aus = summe("aus", lambda x: len(x["personen"]) != 1)
        ek = dict(monat=ein, jahr=ein * 12, brutto=sum(e["_brutto"] for e in quellen), anzahl=len(quellen),
                  quellen=quellen, aus=aus, rest=ein - aus, quote=round(aus / ein * 100) if ein else None,
                  privat=sum(e["_monat"] for e in quellen if e.get("sichtbarkeit") == PRIVAT),
                  mit_ausgaben=vt is not None, je_person=je_person, gem_ein=gem_ein, gem_aus=gem_aus,
                  hat_gemeinsam=bool(gem_aus or gem_ein))
    hb = haushaltsbuch.dashboard_zahlen(ctx, ansicht, meine_person) if perm("haushaltsbuch") else None
    if hb and ek:
        hb["rest"] = ek["rest"] - hb["schnitt"]
    wochentag = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"][TODAY().weekday()]
    return render_template("dashboard.html", stoerungen=wartung.hinweise(user_rights()["admin"]), fristen=fristen, vt=vt, ek=ek, im=im, kz=kz, hb=hb, names=names, data=data, ctx=ctx,
                           ansicht=ansicht, ohne_person=ohne_person,
                           meine_name=names.get("personen", {}).get(meine_person, ""),
                           today_name=f"{wochentag}, {fmt_date(TODAY())}")


# --------------------------------------------------------------------------
# Versicherungen: Übersicht und Lückencheck
# --------------------------------------------------------------------------
ARBEIT_ARTEN = ("Vollzeit", "Teilzeit", "Ausbildung", "Werkstudent", "Selbstständig / Freiberuflich", "Minijob")
EINMAL_SPARTEN = ("Privathaftpflicht", "Hausrat", "Wohngebäude", "Rechtsschutz", "Auslandsreise-Kranken",
                  "Elementarschäden", "Glas", "Haus- und Grundbesitzerhaftpflicht")


def versicherungs_check(ctx):
    """Allgemeine Orientierung: welche üblichen Versicherungen fehlen, welche gibt es mehrfach.
    Ergebnis: Liste von dict(sparte, stufe, status ('ok'|'fehlt'|'pruefen'|'doppelt'|'info'), text, vertraege)."""
    data, names, _ = ctx
    vers = [v for v in data.get("vertraege", []) if ist_versicherung(v) and v.get("status") in ("aktiv", "gekündigt")]
    nach_sparte = {}
    for v in vers:
        if not abgelaufen(v):
            nach_sparte.setdefault(v.get("sparte") or "", []).append(v)
    personen = data.get("personen", [])
    einkommen = data.get("einkommen", []) if "einkommen" in data else []
    hat_kredit = any(v.get("kategorie") == "Kredit & Finanzierung" and v.get("status") == "aktiv"
                     for v in data.get("vertraege", []))
    hat_kfz = any(v.get("kategorie") == "KFZ" for v in data.get("vertraege", []))
    out = []

    def eintrag(sparte, stufe, text, pro_person=None):
        vs = nach_sparte.get(sparte, [])
        if pro_person is not None:
            fehlt = [p for p in pro_person if not any(v.get("person_id") == p["id"] for v in vs)]
            if not pro_person:
                status, text2 = "info", text
            elif fehlt:
                status = "fehlt"
                text2 = text + " Fehlt für: " + ", ".join(names["personen"].get(p["id"], "?") for p in fehlt) + "."
            else:
                status, text2 = "ok", text
        elif not vs:
            status, text2 = ("fehlt" if stufe == "Grundschutz" else "pruefen"), text
        elif len(vs) > 1 and sparte in EINMAL_SPARTEN:
            status, text2 = "doppelt", text + " Es gibt mehrere Verträge – bitte prüfen, ob doppelt versichert."
        else:
            status, text2 = "ok", text
        out.append(dict(sparte=sparte, stufe=stufe, status=status, text=text2, vertraege=vs))
    eintrag("Privathaftpflicht", "Grundschutz",
            "Schützt vor teuren Schäden, die man anderen zufügt. Gilt als wichtigste private Versicherung; "
            "Partner sind meist mitversichert.")
    berufstaetig = [p for p in personen if any(e.get("person_id") == p["id"] and e.get("_monat")
                                                and e.get("art") in ARBEIT_ARTEN for e in einkommen)]
    eintrag("Berufsunfähigkeit", "Grundschutz",
            "Ersetzt das Einkommen, wenn man aus Gesundheitsgründen nicht mehr arbeiten kann. Wichtig für alle, "
            "die von ihrem Arbeitseinkommen leben." + ("" if einkommen else " (Für die Prüfung je Person: "
                                                         "Einkommen im Modul „Arbeit & Einkommen“ erfassen.)"),
            pro_person=berufstaetig if einkommen else None)
    eintrag("Hausrat", "je nach Lage", "Ersetzt die Einrichtung bei Feuer, Wasser, Einbruch. Sinnvoll, wenn die "
            "Einrichtung nicht aus eigener Tasche ersetzt werden könnte.")
    eintrag("Risikolebensversicherung", "je nach Lage",
            "Sichert Partner oder Familie ab, wenn jemand stirbt. Wichtig, wenn einer vom Einkommen des anderen "
            "abhängt" + (" – und es läuft ein Kredit." if hat_kredit else "."))
    immo = immobilien.versicherungs_hinweise(ctx) if "immobilien" in data else {}
    eintrag("Wohngebäude", "Grundschutz" if immo.get("eigentum") else "je nach Lage",
            "Nur bei eigenem Haus oder eigener Wohnung (bei Wohnungen meist über "
            "die Eigentümergemeinschaft). Bei Krediten verlangt die Bank sie in der Regel."
            + (" Ihr habt ein eigenes Objekt erfasst." if immo.get("eigentum") else ""))
    if immo.get("vermietet") or nach_sparte.get("Haus- und Grundbesitzerhaftpflicht"):
        eintrag("Haus- und Grundbesitzerhaftpflicht", "Grundschutz" if immo.get("vermietet") else "optional",
                "Haftet als Eigentümer z. B. für Glatteis vor dem Haus oder herabfallende Dachziegel. Bei vermieteten "
                "Häusern meist nötig – die Privathaftpflicht deckt das oft nicht ab (Bedingungen prüfen).")
    fahrzeuge_ohne = kfz.ohne_versicherung(ctx) if "fahrzeuge" in data else []
    hat_kfz = hat_kfz or any(f.get("status") == "aktiv" for f in data.get("fahrzeuge", []))
    if hat_kfz or nach_sparte.get("Kfz-Haftpflicht / Kasko"):
        eintrag("Kfz-Haftpflicht / Kasko", "Grundschutz", "Kfz-Haftpflicht ist für jedes zugelassene Auto Pflicht.")
        if fahrzeuge_ohne:
            out[-1]["status"] = "fehlt" if not out[-1]["vertraege"] else "pruefen"
            out[-1]["text"] += (" Bei diesen Fahrzeugen ist noch keine Versicherung verknüpft (im Vertrag „Gehört zu "
                                "Fahrzeug“ wählen): " + ", ".join(names["fahrzeuge"].get(f["id"], "?")
                                                                  for f in fahrzeuge_ohne) + ".")
    eintrag("Auslandsreise-Kranken", "je nach Lage", "Kostet meist nur wenige Euro im Jahr und zahlt z. B. den "
            "Rücktransport bei Krankheit im Ausland.")
    for sp in ("Rechtsschutz", "Unfall", "Zahnzusatz", "Krankenzusatz", "Pflegezusatz"):
        if nach_sparte.get(sp):
            eintrag(sp, "optional", "Vorhanden.")
    ohne = nach_sparte.get("", [])
    return out, vers, ohne


@app.route("/versicherungen")
@login_required()
def versicherungen():
    require_module("versicherungen")
    if not (perm("versicherungen") and perm("vertraege")):
        abort(403)
    ctx = filter_ctx(build_context())
    data, names, _ = ctx
    check, vers, ohne_sparte = versicherungs_check(ctx)
    vers.sort(key=lambda v: (SPARTEN.index(v.get("sparte")) if v.get("sparte") in SPARTEN else 99,
                             names["vertraege"].get(v["id"], "").lower()))
    offen = [sch for sch in data.get("schaeden", []) if sch.get("status") in SCHADEN_OFFEN]
    return render_template("versicherungen.html", vers=vers, check=check, ohne_sparte=ohne_sparte, offen=offen,
                           names=names, jahr=sum(v["_monat"] for v in vers) * 12, warn_days=WARN_DAYS)


# --------------------------------------------------------------------------
# Notfallordner: alles Wichtige auf einer druckbaren Seite
# --------------------------------------------------------------------------
@app.route("/notfallordner")
@login_required()
def notfallordner():
    require_module("notfall")
    if not perm("notfall"):
        abort(403)
    ctx = filter_ctx(build_context())
    data, names, _ = ctx
    voll_iban = request.args.get("iban") == "1" and perm("konten", 2)
    konten = sorted((k for k in data.get("konten", []) if k.get("status") != "aufgelöst"),
                    key=lambda k: names["konten"].get(k["id"], "").lower())
    for k in konten:
        k["_iban_voll"] = decrypt(k["iban"]) if voll_iban and k.get("iban") else ""
    if voll_iban:
        audit("Notfallordner mit IBAN angezeigt", "konten")
    else:
        audit("Notfallordner angezeigt")
    vertr = [v for v in data.get("vertraege", []) if v.get("status") in ("aktiv", "gekündigt")]
    vers = sorted((v for v in vertr if ist_versicherung(v)),
                  key=lambda v: SPARTEN.index(v.get("sparte")) if v.get("sparte") in SPARTEN else 99)
    sonst = sorted((v for v in vertr if not ist_versicherung(v)),
                   key=lambda v: (v.get("kategorie") or "", names["vertraege"].get(v["id"], "").lower()))
    infos = {}
    for n in sorted(data.get("notfallinfos", []), key=lambda n: (to_int(n.get("reihenfolge"), 999),
                                                                 (n.get("titel") or "").lower())):
        infos.setdefault(n.get("kategorie") or "Sonstiges", []).append(n)
    infos = [(k, infos[k]) for k in NOTFALL_KATEGORIEN if k in infos]
    personen = []
    for p in sorted(data.get("personen", []), key=lambda p: names["personen"].get(p["id"], "")):
        personen.append(dict(p=p, arbeit=[e for e in data.get("einkommen", []) if e.get("person_id") == p["id"]
                                          and e.get("status") != "beendet"],
                             konten=[k for k in konten if p["id"] in (k.get("person_id"), k.get("person2_id"))]))
    fristen = [x for x in all_deadlines(ctx) if x["tage"] is not None and x["tage"] <= 90 and x["modul"] != "notfall"]
    schaeden = [sch for sch in data.get("schaeden", []) if sch.get("status") in SCHADEN_OFFEN]
    privat = sum(1 for e in data.values() for r in e if r.get("sichtbarkeit") == PRIVAT)
    immo = immobilien.notfall(ctx) if "immobilien" in data else []
    autos = kfz.notfall(ctx) if "fahrzeuge" in data else []
    vorsorge = altersvorsorge.notfall(ctx) if "vorsorge" in data else []
    return render_template("notfallordner.html", infos=infos, personen=personen, konten=konten, vers=vers, immo=immo,
                           autos=autos, vorsorge=vorsorge,
                           sonst=sonst, fristen=fristen, schaeden=schaeden, names=names, voll_iban=voll_iban,
                           privat=privat, stand=fmt_date(TODAY()), kosten=request.args.get("ohnekosten") != "1",
                           pruefung=notfall_stand(), heute=TODAY())


@app.route("/notfallordner/geprueft", methods=["POST"])
@login_required()
def notfall_geprueft():
    require_module("notfall")
    if not perm("notfall", 2):
        abort(403)
    db = get_db()
    for k, v in (("notfall_geprueft", TODAY().isoformat()), ("notfall_geprueft_von", session["user"])):
        db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    db.commit()
    audit("Notfallordner geprüft")
    flash(f"Notiert. Die nächste Erinnerung kommt zum {fmt_date(notfall_stand()['naechste'])}.", "ok")
    return redirect(url_for("notfallordner"))


@app.route("/suche")
@login_required()
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        ctx = build_context()
        ql = q.lower().replace(" ", "")
        for e, ent in ENTITIES.items():
            if entity_level(e) < 1:
                continue
            for r in ctx[0][e]:
                if not visible(e, r, ctx):
                    continue
                hay = " ".join(str(r.get(f["name"]) or "") for f in ent["fields"] if f["type"] not in ("secret", "ref"))
                if ql in hay.lower().replace(" ", "") or q.lower() in hay.lower():
                    results.append((e, r["id"], ctx[1][e][r["id"]]))
    return render_template("search.html", q=q, results=results)


# --------------------------------------------------------------------------
# Generisches CRUD
# --------------------------------------------------------------------------
def get_entity(entity):
    if entity not in ENTITIES:
        abort(404)
    return ENTITIES[entity]


@app.route("/e/<entity>")
@login_required()
def entity_list(entity):
    ent = get_entity(entity)
    need(entity, 1)
    ctx = build_context()
    rows = [r for r in ctx[0][entity] if visible(entity, r, ctx)]
    q = request.args.get("q", "").strip().lower()
    status = request.args.get("status", "")
    kategorie = request.args.get("kategorie", "")
    if status:
        rows = [r for r in rows if (r.get("status") or "") == status]
    if kategorie:
        rows = [r for r in rows if (r.get("kategorie") or "") == kategorie]
    if q:
        def match(r):
            vals = [str(cell_value(entity, r, c, ctx)) for c in ent["list_cols"]]
            vals += [str(r.get(f["name"]) or "") for f in ent["fields"] if f["type"] not in ("secret",)]
            return q in " ".join(vals).lower()
        rows = [r for r in rows if match(r)]
    sort = request.args.get("sort", ent.get("default_sort", ent["list_cols"][0]))
    desc = request.args.get("dir", "desc" if ent.get("default_desc") and "sort" not in request.args else "") == "desc"

    def sortkey(r):
        if sort in ("_ende", "_kuendigen_bis"):
            d = r["_calc"]["ende" if sort == "_ende" else "kuendigen_bis"]
            return (d is None, d or dt.date.max)
        if sort == "_monatlich":
            return (False, r.get("_monat") or 0)
        fm = field_map(entity)
        if sort in fm and fm[sort]["type"] == "date":
            d = parse_date(r.get(sort))
            return (d is None, d or dt.date.max)
        if sort in fm and fm[sort]["type"] in ("money", "number", "int"):
            f = to_float(r.get(sort))
            return (f is None, f or 0)
        if sort not in fm and not sort.startswith("_"):  # z. B. Zeitpunkt des Anlegens
            return (False, str(r.get(sort) or ""))
        return (False, str(cell_value(entity, r, sort, ctx)).lower())
    rows = sorted(rows, key=sortkey, reverse=desc)
    fm = field_map(entity)
    status_opts = fm.get("status", {}).get("options", [])
    kategorie_opts = fm.get("kategorie", {}).get("options", []) if fm.get("kategorie", {}).get("type") == "select" else []
    gekuerzt, alle = 0, rows
    if ent.get("max_rows") and len(rows) > ent["max_rows"] and not (q or status or kategorie):
        gekuerzt, rows = len(rows) - ent["max_rows"], rows[:ent["max_rows"]]  # sehr lange Listen (z. B. Umsätze)
    table = [(r, [cell_value(entity, r, c, ctx) for c in ent["list_cols"]], row_class(entity, r)) for r in rows]
    summe = sum(r.get("_monat") or 0 for r in rows) if entity == "vertraege" else None
    kacheln = next((k for k in (fn(entity, alle, ctx) for _m, fn in _hook("list_kacheln")) if k), [])
    auswertung = next((a for a in (fn(entity, alle, ctx) for _m, fn in _hook("list_auswertung")) if a), None)
    return render_template("list.html", entity=entity, ent=ent, table=table, q=request.args.get("q", ""),
                           can_edit=entity_level(entity) >= 2, status=status, status_opts=status_opts,
                           kategorie=kategorie, kategorie_opts=kategorie_opts, sort=sort, desc=desc, fm=fm,
                           summe=summe, gekuerzt=gekuerzt, kacheln=kacheln, auswertung=auswertung)


@app.route("/e/<entity>/<int:rid>")
@login_required()
def entity_detail(entity, rid):
    ent = get_entity(entity)
    ctx = build_context()
    row = ctx[2][entity].get(rid)
    if not row:
        abort(404)
    need(entity, 1, row)
    fields = []
    for f in ent["fields"]:
        v = row.get(f["name"])
        if f["type"] == "ref":
            disp = ctx[1][f["ref"]].get(v, "")
            ok = v in ctx[1][f["ref"]] and f["ref"] in ENTITIES and row_level(f["ref"], ctx[2][f["ref"]][v]) >= 1
            fields.append((f, disp, (f["ref"], v) if ok else None))
        else:
            fields.append((f, cell_value(entity, row, f["name"], ctx) if f["type"] != "textarea" else (v or ""), None))
    sections, cur = [], None
    for item in fields:
        f, v, link = item
        if f.get("section") or cur is None:
            cur = (f.get("section") or "", [])
            sections.append(cur)
        if v not in (None, "") or (f["type"] == "secret" and row.get(f["name"])):
            cur[1].append(item)
    sections = [sec for sec in sections if sec[1]]
    # Verknüpfte Datensätze
    related = []
    for e2, ent2 in ENTITIES.items():
        if entity_level(e2) < 1:
            continue
        for f2 in ent2["fields"]:
            if f2["type"] == "ref" and f2["ref"] == entity:
                rows2 = [r for r in ctx[0][e2] if r.get(f2["name"]) == rid and row_level(e2, r) >= 1]
                if rows2:
                    cols = [c for c in ent2["list_cols"] if c != f2["name"]][:6]
                    if ent2.get("default_sort"):
                        rows2.sort(key=lambda r: parse_date(r.get(ent2["default_sort"])) or dt.date.min,
                                   reverse=bool(ent2.get("default_desc")))
                    related.append(dict(entity=e2, ent=ent2, label=f2["label"], cols=cols,
                                        rows=[(r, [cell_value(e2, r, c, ctx) for c in cols], row_class(e2, r))
                                              for r in rows2]))
    seen = set()
    related = [r for r in related if not (r["entity"] in seen or seen.add(r["entity"]))]
    extra = {}
    if entity == "vertraege":
        extra["calc"] = row["_calc"]
        extra["monat"] = row["_monat"]
        extra["rest"] = restzahlung(row, row["_calc"])
        extra["beitraege"] = vertrag_extras.verlauf(row)
    if entity == "konten":
        extra["konto"] = dict(abb=row.get("_abb") or [], monat=row.get("_abb_monat") or 0,
                              gebuehr=row.get("_gebuehr_monat") or 0, ein=row.get("_ein_monat") or 0)
    if entity == "einkommen":
        extra["einkommen"] = dict(netto=row["_monat"], brutto=row["_brutto"])
    if entity == "termine":
        d = parse_date(row.get("datum"))
        extra["termin"] = dict(tage=(d - TODAY()).days if d else None,
                               intervall=to_int(row.get("wiederholung_monate"), 0))
    for m, fn in _hook("detail_extra"):
        if entity in m.ENTITY_NAMEN:
            extra[getattr(m, "DETAIL_KEY", m.MODUL)] = fn(entity, row, ctx)
    bilder = images_for(entity, rid, ctx) if entity in BILD_ENTITIES else None
    belege, pl_q, pl_results, pl_error = [], None, None, None
    if entity in BELEG_ENTITIES:
        belege = get_db().execute("SELECT * FROM belege WHERE entity=? AND entity_id=? ORDER BY datum DESC, id",
                                  (entity, rid)).fetchall()
        pl_q = request.args.get("pl_q")
        pl_sort = request.args.get("pl_sort") if request.args.get("pl_sort") in PL_SORTIERUNG else "neu"
        if pl_q is not None and row_level(entity, row) >= 2 and PAPERLESS_URL and PAPERLESS_TOKEN:
            try:
                linked = {b["paperless_id"] for b in belege}
                linked |= gesperrte_dokumente()
                pl_results = [d for d in paperless_search(pl_q, pl_sort) if d["id"] not in linked]
            except PaperlessError as e:
                pl_error = str(e)
        if pl_q is None:
            pl_q = default_paperless_query(entity, row)
    return render_template("detail.html", entity=entity, ent=ent, row=row, fields=fields, sections=sections,
                           related=related, title=ctx[1][entity][rid], extra=extra, warn_days=WARN_DAYS,
                           today_iso=TODAY().isoformat(), cascade_hinweis=CASCADE_HINWEIS.get(entity, ""),
                           can_edit=row_level(entity, row) >= 2,
                           belege=belege, bilder=bilder, BILD_KATEGORIEN=BILD_KATEGORIEN, pl_q=pl_q,
                           bilder_count=sum(len(i) for _, i in bilder) if bilder else 0, pl_results=pl_results,
                           pl_error=pl_error, searched=request.args.get("pl_q") is not None,
                           pl_sort=pl_sort if entity in BELEG_ENTITIES else "neu", PL_SORTIERUNG=PL_SORTIERUNG)


def form_values(entity):
    vals = {}
    for f in ENTITIES[entity]["fields"]:
        raw = request.form.get(f["name"], "").strip()
        if f["type"] == "ref":
            vals[f["name"]] = to_int(raw, None) if raw else None
        elif f["type"] == "int":
            vals[f["name"]] = to_int(raw, None) if raw != "" else None
        elif f["type"] in ("money", "number"):
            fl = to_float(raw)
            vals[f["name"]] = "" if fl is None else (f"{fl:.2f}" if f["type"] == "money" else f"{fl:g}")
        elif f["type"] == "date":
            d = parse_date(raw)
            vals[f["name"]] = d.isoformat() if d else ""
        elif f["type"] == "select" and f.get("options") and raw not in f["options"]:
            vals[f["name"]] = f.get("default", f["options"][0])
        else:
            vals[f["name"]] = raw
    return vals




def _stand(row):
    """Fingerabdruck eines Datensatzes: Damit fällt beim Speichern auf, wenn ihn inzwischen jemand geändert hat."""
    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _unterschiede(ent, gespeichert, eingabe, names):
    """Lesbare Liste der Felder, die gespeichert anders sind als im Formular."""
    out = []
    for f in ent["fields"]:
        a, b = gespeichert.get(f["name"]), eingabe.get(f["name"])
        if f["type"] == "secret" or str(a or "") == str(b or ""):
            continue

        def text(v):
            if v in (None, ""):
                return "leer"
            if f["type"] == "ref":
                return names.get(f["ref"], {}).get(v, AUDIT_PRIVAT)
            return fmt_date(v) if f["type"] == "date" else fmt_money(v) if f["type"] == "money" else str(v)[:80]
        out.append(f"{f['label']}: gespeichert ist „{text(a)}“, in deinem Formular steht „{text(b)}“")
    return out


@app.route("/e/<entity>/neu", methods=["GET", "POST"])
@app.route("/e/<entity>/<int:rid>/bearbeiten", methods=["GET", "POST"])
@login_required("editor")
def entity_edit(entity, rid=None):
    ent = get_entity(entity)
    db = get_db()
    row = None
    if rid:
        row = db.execute(f"SELECT * FROM {entity} WHERE id = ?", (rid,)).fetchone()
        if not row:
            abort(404)
        row = dict(row)
        need(entity, 2, row)
    else:
        need(entity, 2)
    beleg = to_int(request.values.get("beleg"), 0) if entity == "rechnungen" and not rid else 0
    if beleg:
        try:
            meta, vorschlag = eingang.rechnung(beleg)
        except PaperlessError as e:
            flash(str(e), "error")
            return redirect(url_for("pl_eingang"))
    vorher = row or {}
    stand = _stand(vorher) if rid else ""
    request_stand = request.form.get("stand") or stand  # nach einem Eingabefehler gilt weiter der Stand vom Öffnen
    if request.method == "POST":
        vals = form_values(entity)
        names = build_context()[1]
        missing = [f["label"] for f in ent["fields"] if f.get("required") and not vals.get(f["name"])]
        bad_ref = [f["label"] for f in ent["fields"] if f["type"] == "ref" and vals.get(f["name"])
                   and vals[f["name"]] not in names.get(f["ref"], {})
                   and vals[f["name"]] != vorher.get(f["name"])]  # bisherige private Zuordnung darf bleiben
        bad_url = [f["label"] for f in ent["fields"] if f["type"] == "url" and vals.get(f["name"])
                   and not URL_RE.match(vals[f["name"]])]
        if missing:
            flash("Pflichtfelder fehlen: " + ", ".join(missing), "error")
        elif bad_ref:
            flash("Ungültige Auswahl: " + ", ".join(bad_ref), "error")
        elif bad_url:
            flash("Bitte eine vollständige Adresse mit https:// eintragen: " + ", ".join(bad_url), "error")
        elif rid and request.form.get("stand") and request.form["stand"] != stand:
            diff = _unterschiede(ent, vorher, vals, names)
            flash("Nicht gespeichert: Dieser Eintrag wurde geändert, während du ihn bearbeitet hast. "
                  + ("; ".join(diff) + ". " if diff else "")
                  + "Bitte das Formular anpassen und noch einmal speichern. Dann gilt, was im Formular steht.", "error")
            request_stand = stand
        else:
            now = dt.datetime.now().isoformat(timespec="seconds")
            changed = []
            for f in ent["fields"]:
                if f["type"] == "secret":
                    raw = vals[f["name"]]
                    clear = request.form.get(f["name"] + "__clear")
                    if clear:
                        vals[f["name"]] = ""
                        changed.append(f["label"] + " gelöscht")
                    elif raw:
                        vals[f["name"]] = encrypt(raw)
                        changed.append(f["label"] + " geändert")
                    elif row:
                        vals[f["name"]] = row.get(f["name"]) or ""  # unverändert lassen
                elif row and str(row.get(f["name"]) or "") != str(vals[f["name"]] or ""):
                    changed.append(f"{f['label']}: '{row.get(f['name']) or ''}' → '{vals[f['name']] or ''}'")
            cols = list(vals.keys())
            if row:
                # Wer auf „nur für mich“ umstellt, wird Besitzer – sonst wäre der Eintrag danach für ihn selbst
                # unsichtbar (wenn ihn jemand anderes angelegt hat oder er aus einer alten Version stammt).
                if vals.get("sichtbarkeit") == PRIVAT and (row.get("sichtbarkeit") != PRIVAT
                                                           or row.get("owner_id") != session.get("uid")):
                    vals["owner_id"] = session.get("uid")
                    cols.append("owner_id")
                    changed.append(f"nur noch sichtbar für {session.get('user', '-')}")
                db.execute(f"UPDATE {entity} SET {', '.join(c + '=?' for c in cols)}, updated=? WHERE id=?",
                           [vals[c] for c in cols] + [now, rid])
                db.commit()
                if entity == "vertraege":
                    vertrag_extras.merken(db, vorher, vals)
                audit("Geändert", entity, rid, "; ".join(changed)[:2000])
                flash(f"{ent['singular']} gespeichert." + (" Er ist jetzt nur noch für dich sichtbar."
                                                            if "owner_id" in cols else ""), "ok")
            else:
                if beleg:
                    db.execute("BEGIN IMMEDIATE")
                    if not eingang.frei(beleg):
                        db.rollback()
                        abort(409)
                cur = db.execute(f"INSERT INTO {entity} ({', '.join(cols)}, owner_id, created, updated) VALUES "
                                 f"({', '.join('?' * len(cols))}, ?, ?, ?)",
                                 [vals[c] for c in cols] + [session.get("uid"), now, now])
                rid = cur.lastrowid
                if beleg:
                    db.execute("INSERT INTO belege (entity,entity_id,paperless_id,titel,datum,korrespondent,created,username)"
                               " VALUES (?,?,?,?,?,?,?,?)", (entity, rid, beleg, meta["titel"], meta["datum"],
                                                            meta["korrespondent"], now, session.get("user")))
                db.commit()
                audit("Angelegt", entity, rid, display_name(entity, {**vals, "id": rid}))
                flash(f"{ent['singular']} angelegt.", "ok")
            after_save(entity, rid, vals)
            if request.form.get("weiter"):
                return redirect(url_for("entity_edit", entity=entity))
            nxt = request.form.get("next", "")
            return redirect(intern(nxt) or url_for("entity_detail", entity=entity, rid=rid))
        row = {**(row or {}), **{k: v for k, v in vals.items()}}
        for f in ent["fields"]:
            if f["type"] == "secret":
                row[f["name"]] = ""
    if row is None:
        row = {f["name"]: f.get("default", "") for f in ent["fields"]}
        for f in ent["fields"]:  # Vorbelegung per URL, z. B. ?vertrag_id=3
            if request.args.get(f["name"]):
                row[f["name"]] = to_int(request.args[f["name"]], None) if f["type"] == "ref" else request.args[f["name"]]
    if beleg and request.method == "GET":
        row.update(vorschlag)
    ctx = build_context()
    refs = {f["name"]: [(i, n) for i, n in ref_options(f["ref"], ctx)
                        if (row_level(f["ref"], ctx[2][f["ref"]][i]) >= 1
                            and (f.get("ref_filter") != "versicherung" or ist_versicherung(ctx[2][f["ref"]][i])))
                        or (row and row.get(f["name"]) == i)]
            for f in ent["fields"] if f["type"] == "ref"}
    for f in ent["fields"]:
        if f["type"] != "ref":
            continue
        # Zuordnung zu einem privaten Eintrag des anderen: zeigen, dass es sie gibt, und beim Speichern behalten
        alt = vorher.get(f["name"])
        if alt and alt not in ctx[1][f["ref"]]:
            refs[f["name"]].insert(0, (alt, "🔒 privater Eintrag (Zuordnung bleibt)"))
        # Neuer Eintrag zu etwas Privatem (z. B. Tanken beim privaten Auto): auch „nur für mich“ vorschlagen
        if not rid and request.method == "GET" and "sichtbarkeit" in row and "sichtbarkeit" not in request.args:
            if (ctx[2][f["ref"]].get(row.get(f["name"])) or {}).get("sichtbarkeit") == PRIVAT:
                row["sichtbarkeit"] = PRIVAT
    return render_template("form.html", entity=entity, ent=ent, row=row, rid=rid, refs=refs, stand=request_stand,
                           suggest=suggestions(entity), beleg=beleg)


def after_save(entity, rid, vals):
    """Modulspezifische Hinweise nach dem Speichern."""
    for _m, fn in _hook("after_save"):
        fn(entity, rid, vals)
    if entity == "vertraege":
        if vals.get("status") == "gekündigt" and not vals.get("gekuendigt_zum"):
            flash("Hinweis: Bitte noch „Gekündigt zum“ eintragen, damit das Vertragsende im Kalender steht.", "error")
        elif vals.get("status") == "aktiv" and not vals.get("beginn") and not vals.get("ende_manuell"):
            flash("Tipp: Mit Vertragsbeginn oder festem Laufzeitende berechnet das Portal die Kündigungsfrist.", "info")


@app.route("/e/termine/<int:rid>/erledigt", methods=["POST"])
@login_required("editor")
def termin_erledigt(rid):
    get_entity("termine")
    db = get_db()
    row = db.execute("SELECT * FROM termine WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    row = dict(row)
    need("termine", 2, row)
    intervall = to_int(row.get("wiederholung_monate"), 0)
    d = parse_date(row.get("datum")) or TODAY()
    now = dt.datetime.now().isoformat(timespec="seconds")
    if intervall > 0:
        # Monatstag merken: Ein Termin am 31. liegt im Februar am 28., danach aber wieder am 31.
        tag = to_int(row.get("tag_anker"), 0)
        if d.day != min(tag, monthrange(d.year, d.month)[1]):
            tag = d.day  # neu angelegt oder von Hand verschoben
        monat, n = d.replace(day=1), 0
        while True:  # lange liegen gelassen: auf den nächsten Termin in der Zukunft springen
            n += intervall
            m = add_months(monat, n)
            neu = m.replace(day=min(tag, monthrange(m.year, m.month)[1]))
            if neu >= TODAY():
                break
        db.execute("UPDATE termine SET datum=?, tag_anker=?, status='offen', updated=? WHERE id=?",
                   (neu.isoformat(), tag, now, rid))
        audit("Termin erledigt", "termine", rid, f"{fmt_date(d)} erledigt, nächster Termin {fmt_date(neu)}")
        flash(f"Erledigt – nächster Termin am {fmt_date(neu)}.", "ok")
    else:
        db.execute("UPDATE termine SET status='erledigt', updated=? WHERE id=?", (now, rid))
        audit("Termin erledigt", "termine", rid, fmt_date(d))
        flash("Als erledigt markiert.", "ok")
    db.commit()
    return redirect(url_for("entity_detail", entity="termine", rid=rid))


CASCADE = {"mietverhaeltnisse": [("mietzahlungen", "mietverhaeltnis_id")],
           "vertraege": [("beitragsverlauf", "vertrag_id")], **{k: v for m in ERWEITERUNGEN for k, v in getattr(m, "CASCADE", {}).items()}}
CASCADE_HINWEIS = {"schaeden": "Fotos dieses Schadenfalls werden mitgelöscht, verknüpfte Paperless-Dokumente bleiben "
                               "in Paperless.",
                   "einkommen": "Tipp: Status „beendet“ behält die Historie, z. B. für frühere Arbeitgeber.",
                   "konten": "Verträge, die von diesem Konto abgebucht werden, bleiben erhalten – nur die Zuordnung "
                             "wird entfernt. Tipp: Status „aufgelöst“ behält die Historie.",
                   "vertraege": "Termine zu diesem Vertrag bleiben erhalten. Tipp: Status „beendet“ behält die Historie.",
                   "personen": "Verträge und Termine dieser Person bleiben erhalten, die Zuordnung wird entfernt.",
                   "immobilien": "Mietverträge, Kosten, Darlehen und Zählerstände bleiben erhalten, nur die Zuordnung "
                                 "wird entfernt. Tipp: Status „ehemalig“ behält die Historie.",
                   "mietverhaeltnisse": "Die erfassten Mieteingänge dieses Mietvertrags werden mitgelöscht. "
                                        "Tipp: Status „beendet“ behält die Historie.",
                   **{k: v for m in ERWEITERUNGEN for k, v in getattr(m, "CASCADE_HINWEIS", {}).items()}}


@app.route("/e/<entity>/<int:rid>/loeschen", methods=["POST"])
@login_required("editor")
def entity_delete(entity, rid):
    ent = get_entity(entity)
    db = get_db()
    row = db.execute(f"SELECT * FROM {entity} WHERE id = ?", (rid,)).fetchone()
    if not row:
        abort(404)
    need(entity, 2, dict(row))
    name = display_name(entity, dict(row))
    privat = dict(row).get("sichtbarkeit") == PRIVAT
    if privat:
        audit_verbergen(entity, rid)
    # Alles zusammen in den Papierkorb legen. Die Fotodateien bleiben liegen, bis er geleert wird.
    wartung.ablegen(db, entity, dict(row), [
        (e2, col, dict(z)) for e2, col in CASCADE.get(entity, [])
        for z in db.execute(f"SELECT * FROM {e2} WHERE {col}=?", (rid,)).fetchall()])
    # Abhängige Datensätze mitlöschen (z. B. km-Stände eines Fahrzeugs)
    for e2, col in CASCADE.get(entity, []):
        ids = [r[0] for r in db.execute(f"SELECT id FROM {e2} WHERE {col}=?", (rid,))]
        for i in ids:
            if (dict(db.execute(f"SELECT * FROM {e2} WHERE id=?", (i,)).fetchone())).get("sichtbarkeit") == PRIVAT:
                audit_verbergen(e2, i)
            db.execute("DELETE FROM belege WHERE entity=? AND entity_id=?", (e2, i))
            db.execute("DELETE FROM bilder WHERE entity=? AND entity_id=?", (e2, i))
        db.execute(f"DELETE FROM {e2} WHERE {col}=?", (rid,))
    # Verweise auf diesen Datensatz lösen
    for e2, ent2 in ALL_ENTITIES.items():
        for f2 in ent2["fields"]:
            if f2["type"] == "ref" and f2["ref"] == entity:
                db.execute(f"UPDATE {e2} SET {f2['name']} = NULL WHERE {f2['name']} = ?", (rid,))
    db.execute(f"DELETE FROM {entity} WHERE id = ?", (rid,))
    db.execute("DELETE FROM belege WHERE entity = ? AND entity_id = ?", (entity, rid))
    db.execute("DELETE FROM bilder WHERE entity = ? AND entity_id = ?", (entity, rid))
    db.commit()
    audit("Gelöscht", entity, rid, AUDIT_PRIVAT if privat else name)
    flash(f"{ent['singular']} „{name}“ gelöscht. Im 🗑 Papierkorb lässt sich das {wartung.TAGE_PAPIERKORB} Tage lang "
          "rückgängig machen.", "ok")
    return redirect(url_for("entity_list", entity=entity))


@app.route("/e/<entity>/<int:rid>/geheim/<field>", methods=["POST"])
@login_required("editor")
def reveal(entity, rid, field):
    get_entity(entity)
    f = field_map(entity).get(field)
    if not f or f["type"] != "secret":
        abort(404)
    full = get_db().execute(f"SELECT * FROM {entity} WHERE id = ?", (rid,)).fetchone()
    if not full:
        abort(404)
    need(entity, 2, dict(full))
    row = (full[field],)
    audit("Angezeigt", entity, rid, f["label"])
    return jsonify(value=decrypt(row[0]))


# --------------------------------------------------------------------------
# Fristenkalender + persönliches Kalender-Abo (iPhone, Mac, Outlook, Google)
# --------------------------------------------------------------------------
ICS_TOKEN = _load_or_create_key("ICS_TOKEN", "ics.token", lambda: secrets.token_urlsafe(24).encode()).decode()


def require_module(mod):
    if mod not in ENABLED_MODULES:
        abort(404)


def user_ics_token(uid):
    """Geheimer Teil des persönlichen Abo-Links. Ändert sich, wenn ics.token im Volume gelöscht wird."""
    row = get_db().execute("SELECT ics_salz FROM users WHERE id=?", (uid,)).fetchone()
    salz = f"-{row[0]}" if row and row[0] else ""  # erst nach „Neuen Link erzeugen“ gesetzt, alte Links gelten weiter
    return hmac.new(ICS_TOKEN.encode(), f"user-{uid}{salz}".encode(), hashlib.sha256).hexdigest()[:32]


def user_ics_url(uid):
    return url_for("calendar_ics", uid=uid, token=user_ics_token(uid), _external=True)


@app.route("/kalender")
@login_required()
def calendar():
    ctx = filter_ctx(build_context())
    tage = to_int(request.args.get("tage"), 365)
    items = [x for x in all_deadlines(ctx) if x["tage"] is None or x["tage"] <= tage]
    art = request.args.get("art") or ""
    arten = sorted({x["art"] for x in items if x.get("art")})
    if art:
        items = [x for x in items if x.get("art") == art]
    groups = []
    for x in items:
        key = "Ohne Datum" if x["datum"] is None else ("Überfällig" if x["tage"] < 0 else f"{haushaltsbuch.MONATE[x['datum'].month - 1]} {x['datum'].year}")
        if not groups or groups[-1][0] != key:
            groups.append((key, []))
        groups[-1][1].append(x)
    groups.sort(key=lambda g_: 0 if g_[0] == "Überfällig" else (2 if g_[0] == "Ohne Datum" else 1))
    return render_template("kalender.html", groups=groups, tage=tage, art=art, arten=arten,
                           ics_url=user_ics_url(session["uid"]))


@app.route("/kalender/neuer-link", methods=["POST"])
@login_required()
def calendar_new_link():
    db = get_db()
    db.execute("UPDATE users SET ics_salz=? WHERE id=?", (secrets.token_hex(8), session["uid"]))
    db.commit()
    audit("Kalender-Link erneuert")
    flash("Neuer Kalender-Link erzeugt. Der alte gilt nicht mehr – bitte das Abo auf deinen Geräten neu einrichten.", "ok")
    return redirect(url_for("calendar") + "#abo")


@app.route("/kalender/<int:uid>.ics")
def calendar_ics(uid):
    if not hmac.compare_digest(request.args.get("token", "").encode(), user_ics_token(uid).encode()):
        abort(403)
    row = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        abort(404)
    g._rights, g._uid = _rights_from_row(row), uid  # Fristen genau so, wie dieser Benutzer sie sieht
    ctx = filter_ctx(build_context())

    def esc(t):
        return str(t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{esc(BRAND_NAME)}//Fristen//DE",
             f"X-WR-CALNAME:{esc(BRAND_NAME)}", "X-WR-TIMEZONE:Europe/Berlin", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    basis = (mail_modul._settings(get_db()).get("portal_url") or "").rstrip("/")
    for x in all_deadlines(ctx):
        if not x["datum"]:
            continue
        uid_ev = hashlib.sha256(f"{x['link_entity']}-{x['link_id']}-{x['titel']}".encode()).hexdigest()[:40]
        summary = f"{x['bezug']}: {x['titel']}" if x["bezug"] else x["titel"]
        # „@haushaltsportal“ ist eine interne Kennung und bleibt gleich (sonst doppelte Termine im Kalender)
        ev = ["BEGIN:VEVENT", f"UID:{uid_ev}@haushaltsportal", f"DTSTAMP:{now}",
              f"DTSTART;VALUE=DATE:{x['datum'].strftime('%Y%m%d')}",
              f"DTEND;VALUE=DATE:{(x['datum'] + dt.timedelta(days=1)).strftime('%Y%m%d')}",
              f"SUMMARY:{esc(summary)}", f"CATEGORIES:{esc(x.get('art') or 'Frist')}", "TRANSP:TRANSPARENT"]
        if basis:
            ev.append("URL:" + basis + (x.get("pfad") or f"/e/{x['link_entity']}/{x['link_id']}"))
        lines += ev + ["BEGIN:VALARM", "TRIGGER:-P7D", "ACTION:DISPLAY", f"DESCRIPTION:{esc(summary)}", "END:VALARM",
                       "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(lines) + "\r\n", mimetype="text/calendar",
                    headers={"Content-Disposition": "inline; filename=haushalt.ics"})


# --------------------------------------------------------------------------
# Fotos
# --------------------------------------------------------------------------
def _bild_paths(datei):
    return os.path.join(BILD_DIR, datei), os.path.join(BILD_DIR, "klein", datei)


def delete_images(entity, rid):
    db = get_db()
    for b in db.execute("SELECT datei FROM bilder WHERE entity=? AND entity_id=?", (entity, rid)).fetchall():
        for pth in _bild_paths(b["datei"]):
            try:
                os.remove(pth)
            except OSError:
                pass
    db.execute("DELETE FROM bilder WHERE entity=? AND entity_id=?", (entity, rid))


def images_for(entity, rid, ctx=None):
    """Fotos eines Datensatzes, nach Kategorie gruppiert."""
    db = get_db()
    rows = [dict(b, quelle=None) for b in db.execute(
        "SELECT * FROM bilder WHERE entity=? AND entity_id=? ORDER BY aufgenommen, id", (entity, rid))]
    groups = {}
    for b in rows:
        groups.setdefault(b["kategorie"] or "Sonstiges", []).append(b)
    return [(k, groups[k]) for k in BILD_KATEGORIEN if k in groups]


@app.route("/e/<entity>/<int:rid>/bilder", methods=["POST"])
@login_required("editor")
def bild_upload(entity, rid):
    if entity not in BILD_ENTITIES:
        abort(404)
    get_entity(entity)
    db = get_db()
    target = db.execute(f"SELECT * FROM {entity} WHERE id=?", (rid,)).fetchone()
    if not target:
        abort(404)
    need(entity, 2, dict(target))
    from PIL import Image, ImageOps
    os.makedirs(os.path.join(BILD_DIR, "klein"), exist_ok=True)
    kategorie = request.form.get("kategorie") if request.form.get("kategorie") in BILD_KATEGORIEN else "Sonstiges"
    beschreibung = request.form.get("beschreibung", "").strip()
    ok, fehler = 0, []
    for f in request.files.getlist("fotos"):
        if not f or not f.filename:
            continue
        try:
            img = Image.open(f.stream)
            img.load()
            aufgenommen = None
            try:
                exif = img.getexif()
                raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
                if raw:
                    aufgenommen = dt.datetime.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S").isoformat()
            except Exception:
                pass
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail((BILD_MAX_PX, BILD_MAX_PX))
            name = secrets.token_hex(16) + ".jpg"
            gross, klein = _bild_paths(name)
            img.save(gross, "JPEG", quality=85, optimize=True)   # ohne EXIF/GPS gespeichert
            t = img.copy()
            t.thumbnail((480, 480))
            t.save(klein, "JPEG", quality=80)
            db.execute("""INSERT INTO bilder (entity, entity_id, datei, kategorie, beschreibung, aufgenommen,
                          breite, hoehe, bytes, created, username) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                       (entity, rid, name, kategorie, beschreibung,
                        aufgenommen or dt.datetime.now().isoformat(timespec="seconds"), img.width, img.height,
                        os.path.getsize(gross), dt.datetime.now().isoformat(timespec="seconds"), session.get("user")))
            ok += 1
        except Exception:
            fehler.append(f.filename)
    db.commit()
    if ok:
        audit("Fotos hochgeladen", entity, rid, f"{ok} × {kategorie}" + (f": {beschreibung}" if beschreibung else ""))
        flash(f"{ok} Foto(s) gespeichert.", "ok")
    if fehler:
        flash("Nicht lesbar (kein Bild oder HEIC-Format?): " + ", ".join(fehler), "error")
    return redirect(url_for("entity_detail", entity=entity, rid=rid) + "#fotos")


@app.route("/bild/<int:bid>/<groesse>")
@login_required()
def bild_file(bid, groesse):
    b = get_db().execute("SELECT * FROM bilder WHERE id=?", (bid,)).fetchone()
    if not b or groesse not in ("gross", "klein") or b["entity"] not in ENTITIES:
        abort(404)
    owner = get_db().execute(f"SELECT * FROM {b['entity']} WHERE id=?", (b["entity_id"],)).fetchone()
    if not owner:
        abort(404)
    need(b["entity"], 1, dict(owner))
    from flask import send_file
    gross, klein = _bild_paths(b["datei"])
    resp = send_file(klein if groesse == "klein" else gross, mimetype="image/jpeg",
                     download_name=f"foto_{bid}.jpg", as_attachment=request.args.get("download") == "1")
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@app.route("/bild/<int:bid>/loeschen", methods=["POST"])
@login_required("editor")
def bild_delete(bid):
    db = get_db()
    b = db.execute("SELECT * FROM bilder WHERE id=?", (bid,)).fetchone()
    if not b or b["entity"] not in ENTITIES:
        abort(404)
    owner = db.execute(f"SELECT * FROM {b['entity']} WHERE id=?", (b["entity_id"],)).fetchone()
    need(b["entity"], 2, dict(owner) if owner else {})
    for pth in _bild_paths(b["datei"]):
        try:
            os.remove(pth)
        except OSError:
            pass
    db.execute("DELETE FROM bilder WHERE id=?", (bid,))
    db.commit()
    audit("Foto gelöscht", b["entity"], b["entity_id"], b["beschreibung"] or b["kategorie"])
    flash("Foto gelöscht.", "ok")
    back = request.form.get("next", "")
    return redirect(intern(back) or url_for("entity_detail", entity=b["entity"], rid=b["entity_id"]))


# --------------------------------------------------------------------------
# Paperless-ngx
# --------------------------------------------------------------------------
class PaperlessError(Exception):
    pass


PAPERLESS_KEYS = ("paperless_url", "paperless_public_url", "paperless_token", "paperless_ssl")
_PL_STAND = {"stand": None}


def paperless_laden(db, erzwingen=False):
    """Paperless-Einstellungen aus „Admin → Paperless“ übernehmen (sonst die Werte aus der Datei .env).
    Gilt für das ganze Portal; neu geladen wird nur, wenn sich etwas geändert hat."""
    global PAPERLESS_URL, PAPERLESS_PUBLIC_URL, PAPERLESS_TOKEN, PAPERLESS_VERIFY_SSL
    row = db.execute("SELECT value FROM portal_settings WHERE key='paperless_stand'").fetchone()
    stand = row[0] if row else ""
    if not erzwingen and stand == _PL_STAND["stand"]:
        return
    w = dict(db.execute(f"SELECT key, value FROM portal_settings WHERE key IN ({', '.join('?' * len(PAPERLESS_KEYS))})",
                        PAPERLESS_KEYS).fetchall())
    if w.get("paperless_url"):
        PAPERLESS_URL = w["paperless_url"].rstrip("/")
        PAPERLESS_PUBLIC_URL = (w.get("paperless_public_url") or PAPERLESS_URL).rstrip("/")
        token = decrypt(w.get("paperless_token") or "")
        PAPERLESS_TOKEN = "" if token.startswith("⚠") else token
        PAPERLESS_VERIFY_SSL = w.get("paperless_ssl", "1") != "0"
    else:
        PAPERLESS_URL, PAPERLESS_PUBLIC_URL = PAPERLESS_ENV["url"], PAPERLESS_ENV["public"]
        PAPERLESS_TOKEN, PAPERLESS_VERIFY_SSL = PAPERLESS_ENV["token"], PAPERLESS_ENV["ssl"]
    _PL_CACHE["corr"] = (0, {})
    _PL_STAND["stand"] = stand


_PL_CACHE = {"corr": (0, {})}


@app.before_request
def sync_paperless():
    paperless_laden(get_db())


@app.route("/admin/paperless", methods=["GET", "POST"])
@login_required("admin")
def paperless_settings():
    db = get_db()
    werte = dict(db.execute(f"SELECT key, value FROM portal_settings WHERE key IN "
                            f"({', '.join('?' * len(PAPERLESS_KEYS))})", PAPERLESS_KEYS).fetchall())
    if request.method == "POST":
        aktion = request.form.get("aktion")

        def setzen(key, value):
            db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        if aktion == "speichern":
            url = request.form.get("paperless_url", "").strip().rstrip("/")
            public = request.form.get("paperless_public_url", "").strip().rstrip("/")
            falsch = [n for n, u in (("Adresse für das Portal", url), ("Adresse im Browser", public))
                      if u and not URL_RE.match(u)]
            if not url:
                flash("Bitte die Adresse von Paperless eintragen (z. B. http://paperless:8000).", "error")
            elif falsch:
                flash("Bitte eine vollständige Adresse mit http:// oder https:// eintragen: " + ", ".join(falsch),
                      "error")
            else:
                setzen("paperless_url", url)
                setzen("paperless_public_url", public)
                setzen("paperless_ssl", "1" if request.form.get("paperless_ssl") else "0")
                token = request.form.get("paperless_token", "").strip()
                if token:
                    setzen("paperless_token", encrypt(token))
                elif request.form.get("token_loeschen"):
                    setzen("paperless_token", "")
                setzen("paperless_stand", dt.datetime.now().isoformat(timespec="microseconds"))
                db.commit()
                paperless_laden(db, erzwingen=True)
                audit("Paperless eingerichtet", detail=url + (" (neuer API-Token)" if token else ""))
                flash("Paperless-Einstellungen gespeichert. Sie gelten ab sofort für alle Benutzer.", "ok")
        elif aktion == "zuruecksetzen":
            db.execute(f"DELETE FROM portal_settings WHERE key IN ({', '.join('?' * len(PAPERLESS_KEYS))})",
                       PAPERLESS_KEYS)
            db.execute("INSERT INTO portal_settings (key, value) VALUES ('paperless_stand', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (dt.datetime.now().isoformat(timespec="microseconds"),))
            db.commit()
            paperless_laden(db, erzwingen=True)
            audit("Paperless-Einstellungen entfernt")
            flash("Einstellungen im Portal entfernt." + (" Es gelten wieder die Werte aus der Datei .env."
                                                          if PAPERLESS_ENV["url"] else ""), "ok")
        elif aktion == "test":
            try:
                d = paperless_request("/api/documents/", {"page_size": 1, "fields": "id"}, timeout=10)
                if not isinstance(d, dict) or "count" not in d or not isinstance(d.get("results"), list):
                    raise PaperlessError("Die Antwort enthält keine Dokumentenliste. Bitte die Adresse prüfen.")
                flash(f"Verbindung klappt: Paperless enthält {d.get('count', 0)} Dokumente.", "ok")
                audit("Paperless-Verbindung getestet", detail="ok")
            except PaperlessError as e:
                flash(f"Verbindung fehlgeschlagen: {e}", "error")
        return redirect(url_for("paperless_settings"))
    im_portal = bool(werte.get("paperless_url"))
    return render_template("paperless_einstellungen.html", werte=werte, im_portal=im_portal,
                           aktiv=bool(PAPERLESS_URL and PAPERLESS_TOKEN), token_gesetzt=bool(PAPERLESS_TOKEN),
                           env=PAPERLESS_ENV, env_aktiv=bool(PAPERLESS_ENV["url"]) and not im_portal,
                           ssl=PAPERLESS_VERIFY_SSL if im_portal or PAPERLESS_ENV["url"] else True,
                           url=PAPERLESS_URL, public=PAPERLESS_PUBLIC_URL)


class PaperlessFehlt(PaperlessError):
    pass


def paperless_request(path, params=None, raw=False, timeout=15, upload=None):
    if not (PAPERLESS_URL and PAPERLESS_TOKEN):
        raise PaperlessError("Paperless ist nicht eingerichtet – Adresse und API-Token unter „Paperless“ in den "
                             "Admin-Einstellungen eintragen.")
    url = PAPERLESS_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Token {PAPERLESS_TOKEN}",
                                               "Accept": "application/json" if not raw else "*/*"})
    if upload:
        req.data, typ = upload
        req.add_header("Content-Type", typ)
    ctx = None
    if url.startswith("https") and not PAPERLESS_VERIFY_SSL:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise PaperlessError("Paperless lehnt den Zugriff ab – API-Token oder Berechtigungen prüfen.")
        if e.code == 404:
            if path.startswith("/api/documents/") and path != "/api/documents/" and not upload:
                raise PaperlessFehlt("Dokument in Paperless nicht gefunden.")
            raise PaperlessError("Paperless-Adresse und API-Pfad prüfen.")
        if e.code == 413:
            raise PaperlessError("Datei zu groß für Paperless oder den Reverse-Proxy.")
        raise PaperlessError(f"Paperless meldet Fehler {e.code}.")
    except (urllib.error.URLError, OSError) as e:
        raise PaperlessError(f"Paperless nicht erreichbar ({getattr(e, 'reason', e)}).")
    if raw:
        return resp
    with resp:
        try:
            data = json.load(resp)
            if path == "/api/tasks/":
                if not isinstance(data, list) and not (isinstance(data, dict) and isinstance(data.get("results"), list)):
                    raise ValueError()
            elif not upload:
                if not isinstance(data, dict):
                    raise ValueError()
                if path in ("/api/documents/", "/api/correspondents/") and not isinstance(data.get("results"), list):
                    raise ValueError()
                if path.startswith("/api/documents/") and path != "/api/documents/" and str(data.get("id")) != path.split("/")[3]:
                    raise ValueError()
            return data
        except ValueError:
            raise PaperlessError("Ungültige Antwort. Bitte die Paperless-Adresse und die Weiterleitung prüfen.")


def paperless_correspondents():
    ts, data = _PL_CACHE["corr"]
    if time.time() - ts < 300:
        return data
    try:
        res = paperless_request("/api/correspondents/", {"page_size": 1000})
        data = {c["id"]: c["name"] for c in res.get("results", [])}
    except PaperlessError:
        data = {}
    _PL_CACHE["corr"] = (time.time(), data)
    return data


def _pl_doc(d, corr):
    return dict(id=d["id"], titel=d.get("title") or f"Dokument {d['id']}",
                datum=(d.get("created_date") or d.get("created") or "")[:10],
                korrespondent=corr.get(d.get("correspondent"), ""))


PL_SORTIERUNG = {"neu": ("Neueste zuerst", "-created"), "alt": ("Älteste zuerst", "created"),
                 "treffer": ("Beste Treffer", None)}


def paperless_search(q, sort="neu"):
    """Dokumente in Paperless suchen. sort: neu | alt | treffer (Relevanz der Volltextsuche)."""
    corr = paperless_correspondents()
    q = (q or "").strip()
    if sort not in PL_SORTIERUNG:
        sort = "neu"
    ordering = PL_SORTIERUNG[sort][1] or "-created"
    fields = "id,title,created,created_date,correspondent"
    if not q:
        res = paperless_request("/api/documents/", {"ordering": ordering, "page_size": 50, "fields": fields})
        docs = res.get("results", [])
    else:
        # 1. Volltextsuche (inkl. OCR-Text), 2. Fallback: Titel/Inhalt enthält
        params = {"query": q, "page_size": 50, "fields": fields}
        if PL_SORTIERUNG[sort][1]:
            params["ordering"] = ordering
        try:
            docs = paperless_request("/api/documents/", params).get("results", [])
        except PaperlessError:
            docs = []
        if not docs:
            docs = paperless_request("/api/documents/", {"title_content": q, "ordering": ordering,
                                                         "page_size": 50, "fields": fields}).get("results", [])
    out = [_pl_doc(d, corr) for d in docs]
    if sort in ("neu", "alt"):  # sicherheitshalber auch hier sortieren (ältere Paperless-Versionen)
        out.sort(key=lambda d: d["datum"] or "", reverse=(sort == "neu"))
    return out


def default_paperless_query(entity, row):
    """Suchbegriff, mit dem die Paperless-Suche auf der Detailseite vorbelegt wird."""
    keys = {"vertraege": ("vertragsnummer", "kundennummer", "anbieter"), "termine": ("titel",),
            "konten": ("iban_ende", "bank"), "einkommen": ("arbeitgeber",),
            "schaeden": ("schadennummer", "titel"), "notfallinfos": ("titel",),
            **{k: v for m in ERWEITERUNGEN for k, v in getattr(m, "PAPERLESS_SUCHE", {}).items()}}.get(entity, ())
    for k in keys:
        if row.get(k):
            return str(row[k])
    return ""


def gesperrte_dokumente():
    """Paperless-Nummern, die nur an Einträgen hängen, die der Benutzer nicht sehen darf (privat oder ohne Recht für
    das Modul) – auch wenn diese im Papierkorb liegen. Ausgeschaltete Module ändern daran nichts."""
    db = get_db()
    rechte = user_rights()["mods"]
    frei, gesperrt = set(), set()

    def merken(entity, zeile, doc_id):
        if entity in ALL_ENTITIES and zeile:
            darf = rechte.get(ALL_ENTITIES[entity]["module"], 0) >= 1 and not fremd_privat(zeile)
            (frei if darf else gesperrt).add(doc_id)
    for b in db.execute("SELECT entity, entity_id, paperless_id FROM belege").fetchall():
        if b["entity"] in ALL_ENTITIES:
            r = db.execute(f"SELECT * FROM {b['entity']} WHERE id=?", (b["entity_id"],)).fetchone()
            merken(b["entity"], dict(r) if r else None, b["paperless_id"])
    for p in db.execute("SELECT entity, daten FROM papierkorb").fetchall():
        d = json.loads(p["daten"])
        zeilen = {(p["entity"], d["zeile"]["id"]): d["zeile"], **{(t, z["id"]): z for t, _s, z in d["kinder"]}}
        for b in d["belege"]:
            merken(b["entity"], zeilen.get((b["entity"], b["entity_id"])), b["paperless_id"])
    return gesperrt - frei


def _check_linked(doc_id):
    """Nur verknüpfte Dokumente, und nur wenn der Benutzer einen der verknüpften Datensätze sehen darf."""
    db = get_db()
    links = db.execute("SELECT entity, entity_id FROM belege WHERE paperless_id=?", (doc_id,)).fetchall()
    if not links:
        abort(404)
    for e, i in links:
        if e in ENTITIES:
            r = db.execute(f"SELECT * FROM {e} WHERE id=?", (i,)).fetchone()
            if r and row_level(e, dict(r)) >= 1:
                return
    abort(403)


@app.route("/e/<entity>/<int:rid>/belege", methods=["POST"])
@login_required("editor")
def beleg_add(entity, rid):
    if entity not in BELEG_ENTITIES:
        abort(404)
    db = get_db()
    target = db.execute(f"SELECT * FROM {entity} WHERE id=?", (rid,)).fetchone()
    if not target:
        abort(404)
    need(entity, 2, dict(target))
    doc_id = to_int(request.form.get("paperless_id", "").strip().lstrip("#"), None)
    if not doc_id:
        flash("Bitte eine gültige Paperless-Dokument-ID angeben.", "error")
        return redirect(url_for("entity_detail", entity=entity, rid=rid))
    if doc_id in gesperrte_dokumente():
        flash("Dieses Dokument gibt es nicht oder es ist für dich nicht freigegeben.", "error")
        return redirect(url_for("entity_detail", entity=entity, rid=rid))
    meta = dict(titel=request.form.get("titel") or f"Paperless-Dokument {doc_id}", datum="", korrespondent="")
    if PAPERLESS_URL and PAPERLESS_TOKEN:
        try:
            meta = _pl_doc(paperless_request(f"/api/documents/{doc_id}/"), paperless_correspondents())
        except PaperlessError as e:
            flash(str(e), "error")
            return redirect(url_for("entity_detail", entity=entity, rid=rid))
    return beleg_speichern(entity, rid, doc_id, meta)


def beleg_speichern(entity, rid, doc_id, meta):
    db = get_db()
    try:
        db.execute("INSERT INTO belege (entity, entity_id, paperless_id, titel, datum, korrespondent, created, username)"
                   " VALUES (?,?,?,?,?,?,?,?)", (entity, rid, doc_id, meta["titel"], meta["datum"],
                                                 meta["korrespondent"], dt.datetime.now().isoformat(timespec="seconds"),
                                                 session.get("user")))
        db.commit()
        audit("Beleg verknüpft", entity, rid, f"Paperless #{doc_id} {meta['titel']}")
        flash(f"Beleg „{meta['titel']}“ verknüpft.", "ok")
    except sqlite3.IntegrityError:
        flash("Dieser Beleg ist bereits verknüpft.", "error")
    return redirect(url_for("entity_detail", entity=entity, rid=rid) + "#belege")


@app.route("/e/<entity>/<int:rid>/belege/<int:bid>/entfernen", methods=["POST"])
@login_required("editor")
def beleg_remove(entity, rid, bid):
    db = get_db()
    b = db.execute("SELECT * FROM belege WHERE id=? AND entity=? AND entity_id=?", (bid, entity, rid)).fetchone()
    if not b or entity not in ENTITIES:
        abort(404)
    target = db.execute(f"SELECT * FROM {entity} WHERE id=?", (rid,)).fetchone()
    need(entity, 2, dict(target) if target else {})
    db.execute("DELETE FROM belege WHERE id=?", (bid,))
    db.commit()
    audit("Beleg entfernt", entity, rid, f"Paperless #{b['paperless_id']} {b['titel']}")
    flash("Verknüpfung entfernt (das Dokument bleibt in Paperless erhalten).", "ok")
    return redirect(url_for("entity_detail", entity=entity, rid=rid) + "#belege")


@app.route("/paperless/<int:doc_id>/vorschau")
@login_required()
def paperless_thumb(doc_id):
    _check_linked(doc_id)
    try:
        resp = paperless_request(f"/api/documents/{doc_id}/thumb/", raw=True)
    except PaperlessFehlt:
        try:
            paperless_request(f"/api/documents/{doc_id}/", {"fields": "id"})
        except PaperlessFehlt:
            return app.send_static_file("beleg-fehlt.svg")
        except PaperlessError:
            pass
        return app.send_static_file("doc.svg")
    except PaperlessError:
        return app.send_static_file("doc.svg")
    with resp:
        data = resp.read()
        ctype = resp.headers.get("Content-Type", "image/webp").split(";")[0].strip().lower()
    if ctype not in PAPERLESS_ANZEIGEN or not ctype.startswith("image/"):
        return app.send_static_file("doc.svg")
    return Response(data, mimetype=ctype, headers={"Cache-Control": "private, max-age=3600"})


# Nur diese Dateiarten zeigt der Browser direkt an
PAPERLESS_ANZEIGEN = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "text/plain"}


@app.route("/paperless/<int:doc_id>/datei")
@login_required()
def paperless_download(doc_id):
    _check_linked(doc_id)
    try:
        resp = paperless_request(f"/api/documents/{doc_id}/download/", raw=True, timeout=60)
    except PaperlessError as e:
        flash(str(e), "error")
        return redirect(request.referrer or url_for("dashboard"))
    with resp:
        data = resp.read()
        ctype = resp.headers.get("Content-Type", "application/pdf").split(";")[0].strip().lower()
        disp = resp.headers.get("Content-Disposition", f"inline; filename=dokument_{doc_id}.pdf")
    audit("Beleg geöffnet", detail=f"Paperless #{doc_id}")
    dateiname = disp.partition(";")[2]
    if ctype not in PAPERLESS_ANZEIGEN:  # z. B. Webseiten: könnten im Portal Befehle ausführen -> nur herunterladen
        return Response(data, mimetype="application/octet-stream",
                        headers={"Content-Disposition": f"attachment;{dateiname}".rstrip(";")})
    disp = f"inline;{dateiname}".rstrip(";")
    return Response(data, mimetype=ctype, headers={"Content-Disposition": disp,
                                                   "Content-Security-Policy": "frame-ancestors 'none'"})


# --------------------------------------------------------------------------
# Export / Import / Backup
# --------------------------------------------------------------------------
@app.route("/export/<entity>.csv")
@login_required()
def export_csv(entity):
    ent = get_entity(entity)
    need(entity, 1)
    with_secrets = request.args.get("geheim") == "1" and mod_level(ent["module"]) >= 2
    ctx = build_context()
    out = io.StringIO()
    out.write("﻿")  # BOM, damit Excel Umlaute korrekt anzeigt
    w = csv.writer(out, delimiter=";")
    fields = [f for f in ent["fields"] if f["type"] != "secret" or with_secrets]
    extra = ["_ende", "_kuendigen_bis"] if entity == "vertraege" else []
    w.writerow(["ID"] + [f["label"] for f in fields] + [COMPUTED_LABELS[c] for c in extra])
    for r in ctx[0][entity]:
        if not visible(entity, r, ctx):
            continue
        line = [r["id"]]
        for f in fields:
            v = r.get(f["name"])
            if f["type"] == "secret":
                v = decrypt(v)
            elif f["type"] == "ref":
                v = ctx[1][f["ref"]].get(v, "")
            elif f["type"] == "date":
                v = fmt_date(v)
            elif f["type"] == "money" and v:
                v = str(v).replace(".", ",")
            if f["type"] not in ("money", "number", "int", "date"):
                v = csv_text(v)
            line.append(v if v is not None else "")
        line += [computed_value(entity, r, c, ctx) for c in extra]
        w.writerow(line)
    audit("Export" + (" inkl. geschützter Felder" if with_secrets else ""), entity)
    fname = f"{entity}_{TODAY().isoformat()}.csv"
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})


@app.route("/import/<entity>", methods=["GET", "POST"])
@login_required("editor")
def import_csv(entity):
    ent = get_entity(entity)
    if mod_level(ent["module"]) < 2:
        abort(403)
    report = None
    if request.method == "POST":
        file = request.files.get("datei")
        if not file or not file.filename:
            flash("Bitte eine CSV-Datei auswählen.", "error")
        else:
            raw = file.read()
            for enc in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            sample = text[:4096]
            delim = ";" if sample.count(";") >= sample.count(",") else ","
            reader = csv.DictReader(io.StringIO(text), delimiter=delim)
            lookup = {}
            for f in ent["fields"]:
                lookup[f["name"].lower()] = f
                lookup[f["label"].lower()] = f
            mapping = {h: lookup.get((h or "").strip().lower()) for h in (reader.fieldnames or [])}
            unknown = [h for h, f in mapping.items() if f is None and h and h.strip().upper() != "ID"]
            ctx = build_context()
            name_to_id = {e: {n.lower(): i for i, n in ctx[1][e].items()} for e in ENTITIES}
            db = get_db()
            now = dt.datetime.now().isoformat(timespec="seconds")
            ok, errors = 0, []
            for n, line in enumerate(reader, start=2):
                vals = {f["name"]: f.get("default", "") if f["type"] in ("select", "int") else "" for f in ent["fields"]}
                for h, f in mapping.items():
                    if not f:
                        continue
                    v = (line.get(h) or "").strip()
                    if v[:1] == "'" and csv_text(v[1:]) == v:  # Schutzzeichen aus dem eigenen Export wieder entfernen
                        v = v[1:]
                    if f["type"] == "ref":
                        vals[f["name"]] = name_to_id[f["ref"]].get(v.lower()) if v else None
                        if v and vals[f["name"]] is None:
                            errors.append(f"Zeile {n}: {f['label']} „{v}“ nicht gefunden – leer gelassen")
                    elif f["type"] == "date":
                        d = parse_date(v)
                        vals[f["name"]] = d.isoformat() if d else ""
                    elif f["type"] == "int":
                        vals[f["name"]] = to_int(v, None) if v else vals[f["name"]]
                    elif f["type"] in ("money", "number"):
                        fl = to_float(v)
                        vals[f["name"]] = "" if fl is None else (f"{fl:.2f}" if f["type"] == "money" else f"{fl:g}")
                    elif f["type"] == "secret":
                        vals[f["name"]] = encrypt(v)
                    elif v:
                        vals[f["name"]] = v
                for f in ent["fields"]:
                    if f["type"] == "ref" and not isinstance(vals.get(f["name"]), int):
                        vals[f["name"]] = None
                if not any(vals.get(f["name"]) for f in ent["fields"] if f.get("required")):
                    if any(v for v in vals.values() if v not in ("", None)):
                        errors.append(f"Zeile {n}: Pflichtfeld fehlt – übersprungen")
                    continue
                for f in ent["fields"]:  # Auswahlfelder: unbekannte Werte auf den Standard setzen
                    if f["type"] == "select" and vals.get(f["name"]) not in f["options"]:
                        vals[f["name"]] = f.get("default", f["options"][0])
                cols = list(vals.keys())
                db.execute(f"INSERT INTO {entity} ({', '.join(cols)}, owner_id, created, updated) VALUES "
                           f"({', '.join('?' * len(cols))}, ?, ?, ?)",
                           [vals[c] for c in cols] + [session.get("uid"), now, now])
                ok += 1
            db.commit()
            audit("Import", entity, None, f"{ok} Datensätze aus {file.filename}")
            report = dict(ok=ok, errors=errors[:100], unknown=unknown)
    return render_template("import.html", entity=entity, ent=ent, report=report)


@app.route("/vorlage/<entity>.csv")
@login_required()
def import_template(entity):
    ent = get_entity(entity)
    need(entity, 1)
    out = io.StringIO()
    out.write("﻿")
    csv.writer(out, delimiter=";").writerow([f["label"] for f in ent["fields"]])
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=vorlage_{entity}.csv"})


DATA_VOLUME = os.environ.get("DATA_VOLUME", "papersbutsmart_data")  # Name des Datenspeichers – nur für Anleitungen
SICHERUNG_DIR = os.path.join(DATA_DIR, "sicherungen")  # automatische Sicherung vor jedem Wiederherstellen
SICHERUNGEN_BEHALTEN = 3
WIEDERHERSTELLEN_MAX_MB = 4096  # Komplett-Backups mit vielen Fotos sind groß
BACKUP_ORDNER = ("bilder", "branding")
_WIEDERHERSTELLEN_SPERRE = threading.Lock()

BACKUP_LIESMICH = """Komplett-Backup {name} vom {datum}
=========================================

Inhalt
  haushalt.db          alle Daten (Verträge, Termine, Benutzer …) – auch die „nur für mich“-Einträge
  encryption.key       SCHLÜSSEL für verschlüsselte Felder, Mailpasswort und die Zwei-Faktor-Anmeldung
  ics.token            geheimer Teil der Kalender-Abo-Links (die Links bleiben gültig)
  bilder/              alle Fotos
  branding/            eigenes Logo / Hintergrund (falls hinterlegt)

WICHTIG: Diese Datei enthält den Schlüssel und alle privaten Einträge beider Benutzer.
Sicher aufbewahren (z. B. verschlüsseltes Laufwerk), nicht per E-Mail verschicken.

Wiederherstellen – am einfachsten im Portal:
  Als Administrator anmelden → 💾 Backup → „Backup wiederherstellen“ → diese ZIP-Datei hochladen.
  Das Portal sichert vorher automatisch den bisherigen Stand.
  Bei einer ganz neuen Installation zuerst mit dem neuen Admin-Zugang anmelden.

Wiederherstellen von Hand auf dem Docker-Host (im Ordner mit docker-compose.yml, ZIP als backup.zip daneben):

  docker compose down
  docker run --rm -v {volume}:/data -v "$PWD":/b alpine sh -c \\
    "rm -f /data/haushalt.db-wal /data/haushalt.db-shm && cd /data && unzip -o /b/backup.zip && chown -R 1000:1000 /data"
  docker compose up -d

„{volume}“ ist der Name des Datenspeichers (Einstellung DATA_VOLUME in der Datei .env).

Falls ENCRYPTION_KEY als Umgebungsvariable gesetzt ist, gilt dieser Wert statt der Datei –
er muss dann zum Backup passen.
"""


def _db_snapshot(path):
    """Konsistente Kopie der Datenbank, auch während gerade gespeichert wird."""
    src = sqlite3.connect(DB_PATH, timeout=15)
    dst = sqlite3.connect(path)
    src.backup(dst)
    dst.close()
    src.close()


def _komplett_zip(ziel, db_kopie=None):
    """Schreibt ein Komplett-Backup (Datenbank, Schlüssel, Fotos, Branding) als ZIP-Datei nach `ziel`.
    db_kopie: diese Kopie der Datenbank statt des jetzigen Stands."""
    import zipfile
    import tempfile
    fd, dbtmp = tempfile.mkstemp(dir=DATA_DIR, prefix=".backup_db_", suffix=".tmp")  # nie auf ein Netzlaufwerk
    os.close(fd)
    try:
        if not db_kopie:
            _db_snapshot(dbtmp)
        with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(db_kopie or dbtmp, "haushalt.db")
            z.writestr("encryption.key", ENC_KEY.decode() if isinstance(ENC_KEY, bytes) else ENC_KEY)
            z.writestr("ics.token", ICS_TOKEN)
            for ordner in BACKUP_ORDNER:
                basis = os.path.join(DATA_DIR, ordner)
                for wurzel, _dirs, dateien in os.walk(basis):
                    for d in dateien:
                        voll = os.path.join(wurzel, d)
                        # Fotos sind schon komprimiert -> nur ablegen (schneller)
                        z.write(voll, os.path.relpath(voll, DATA_DIR),
                                compress_type=zipfile.ZIP_STORED if d.lower().endswith((".jpg", ".png"))
                                else zipfile.ZIP_DEFLATED)
            z.writestr("LIESMICH.txt", BACKUP_LIESMICH.format(name=BRAND_NAME, datum=fmt_date(TODAY()),
                                                              volume=DATA_VOLUME))
    finally:
        if os.path.exists(dbtmp):
            os.remove(dbtmp)


def _backup_dateiname():
    return f"backup_{re.sub(r'[^A-Za-z0-9]+', '_', BRAND_NAME).strip('_') or 'portal'}_{TODAY().isoformat()}.zip"


def _sicherungen():
    """Automatische Sicherungen vor dem Wiederherstellen, neueste zuerst."""
    if not os.path.isdir(SICHERUNG_DIR):
        return []
    out = []
    for d in sorted(os.listdir(SICHERUNG_DIR), reverse=True):
        voll = os.path.join(SICHERUNG_DIR, d)
        if d.endswith(".zip") and os.path.isfile(voll):
            st = os.stat(voll)
            out.append(dict(datei=d, mb=st.st_size / 1024 / 1024,
                            zeit=dt.datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")))
    return out


class BackupFehler(Exception):
    """Backup kann nicht eingespielt werden – der Text wird dem Benutzer angezeigt."""


def _backup_pruefen(z, arbeit):
    """Prüft eine hochgeladene Backup-ZIP. Gibt (Pfad der entpackten Datenbank, Schlüssel, Kalender-Token) zurück."""
    namen = z.namelist()
    for n in namen:  # nur bekannte Dateien, keine Pfade außerhalb des Datenordners
        teile = n.replace("\\", "/").split("/")
        if n.startswith(("/", "\\")) or ".." in teile or ":" in n or (
                n not in ("haushalt.db", "encryption.key", "ics.token", "LIESMICH.txt")
                and teile[0] not in BACKUP_ORDNER):
            raise BackupFehler(f"Die ZIP-Datei enthält eine unerwartete Datei ({n[:80]}). "
                               "Bitte nur ein Komplett-Backup aus dem Portal verwenden.")
    if "haushalt.db" not in namen or "encryption.key" not in namen:
        raise BackupFehler("Das ist kein Komplett-Backup aus dem Portal: haushalt.db oder encryption.key fehlt. "
                           "Bitte die ZIP-Datei von „Komplett-Backup herunterladen“ verwenden.")
    if z.testzip() is not None:
        raise BackupFehler("Die ZIP-Datei ist beschädigt. Bitte ein anderes Backup verwenden.")
    schluessel = z.read("encryption.key").strip()
    try:
        f_neu = Fernet(schluessel)
    except ValueError:
        raise BackupFehler("Der Schlüssel im Backup ist ungültig. Die ZIP-Datei ist vermutlich beschädigt.")
    env_key = os.environ.get("ENCRYPTION_KEY")
    if env_key and env_key.strip().encode() != schluessel:
        raise BackupFehler("In der Datei .env ist ENCRYPTION_KEY eingetragen, und dieser Schlüssel passt nicht zum "
                           "Backup. Verschlüsselte Felder und die Zwei-Faktor-Anmeldung wären danach unlesbar. "
                           "Bitte ENCRYPTION_KEY aus der .env entfernen (oder den Wert aus encryption.key im Backup "
                           "eintragen) und das Portal neu starten.")
    token = z.read("ics.token").decode("utf-8", "replace").strip() if "ics.token" in namen else ""
    db_pfad = os.path.join(arbeit, "haushalt.db")
    with z.open("haushalt.db") as quelle, open(db_pfad, "wb") as ziel:
        while True:
            stueck = quelle.read(1024 * 1024)
            if not stueck:
                break
            ziel.write(stueck)
    try:
        con = sqlite3.connect(db_pfad)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupFehler("Die Datenbank im Backup ist beschädigt.")
            admins = con.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            tabellen = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            probe = con.execute("SELECT value FROM portal_settings WHERE key='schluessel_probe'").fetchone() \
                if "portal_settings" in tabellen else None
            if not probe and "totp_secret" in {r[1] for r in con.execute("PRAGMA table_info(users)")}:
                probe = con.execute("SELECT totp_secret FROM users WHERE COALESCE(totp_secret, '') <> '' "
                                    "LIMIT 1").fetchone()  # ältere Backups ohne Prüfwert
        finally:
            con.close()
    except sqlite3.DatabaseError:
        raise BackupFehler("Die Datei haushalt.db im Backup ist keine lesbare Datenbank.")
    if not admins:
        raise BackupFehler("Im Backup gibt es keinen Administrator – danach könnte sich niemand mehr anmelden.")
    if probe:
        try:
            f_neu.decrypt(probe[0].encode())
        except InvalidToken:
            raise BackupFehler("Der Schlüssel im Backup passt nicht zu den Daten. Die ZIP-Datei ist vermutlich "
                               "beschädigt oder zusammengestückelt.")
    return db_pfad, schluessel, token


def backup_einspielen(zip_pfad):
    """Spielt ein Komplett-Backup ein. Vorher wird der bisherige Stand unter sicherungen/ abgelegt.
    Gibt den Dateinamen dieser Sicherung zurück; Fehler kommen als BackupFehler."""
    global ENC_KEY, fernet, ICS_TOKEN
    import shutil
    import tempfile
    import zipfile
    try:
        z = zipfile.ZipFile(zip_pfad)
    except (zipfile.BadZipFile, OSError):
        raise BackupFehler("Das ist keine ZIP-Datei. Bitte das Komplett-Backup aus dem Portal hochladen.")
    arbeit = tempfile.mkdtemp(dir=DATA_DIR, prefix=".wiederherstellen_")
    try:
        with z:
            db_pfad, schluessel, token = _backup_pruefen(z, arbeit)
            # 1. Bisherigen Stand sichern – so lässt sich alles rückgängig machen
            os.makedirs(SICHERUNG_DIR, exist_ok=True)
            sicherung = f"vor_wiederherstellung_{dt.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.zip"
            _komplett_zip(os.path.join(SICHERUNG_DIR, sicherung + ".tmp"))
            os.replace(os.path.join(SICHERUNG_DIR, sicherung + ".tmp"), os.path.join(SICHERUNG_DIR, sicherung))
            for alt in _sicherungen()[SICHERUNGEN_BEHALTEN:]:
                os.remove(os.path.join(SICHERUNG_DIR, alt["datei"]))
            # 2. Fotos und Branding erst neben den alten Ordnern auspacken, dann austauschen
            for n in z.namelist():
                if n.split("/")[0] in BACKUP_ORDNER and not n.endswith("/"):
                    z.extract(n, arbeit)
        # 3. Datenbank übernehmen: über SQLite selbst, so stört es keine offenen Verbindungen
        src = sqlite3.connect(db_pfad)
        dst = sqlite3.connect(DB_PATH, timeout=30)
        try:
            benutzer_nr = dst.execute("SELECT value FROM portal_settings WHERE key='benutzer_nr'").fetchone()[0]
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        for ordner in BACKUP_ORDNER:
            ziel, neu = os.path.join(DATA_DIR, ordner), os.path.join(arbeit, ordner)
            if os.path.isdir(ziel):
                os.replace(ziel, os.path.join(arbeit, ordner + "_alt"))
            if os.path.isdir(neu):
                os.replace(neu, ziel)
        os.makedirs(BILD_DIR, exist_ok=True)
        # 4. Schlüssel übernehmen (Werte aus .env haben Vorrang und wurden oben geprüft)
        if not os.environ.get("ENCRYPTION_KEY"):
            _datei_schreiben("encryption.key", schluessel)
        ENC_KEY, fernet = schluessel, Fernet(schluessel)
        if token and not os.environ.get("ICS_TOKEN"):
            _datei_schreiben("ics.token", token.encode())
            ICS_TOKEN = token
        # 5. Ältere Backups auf den aktuellen Stand bringen, zwischengespeicherte Einstellungen neu laden
        init_db()
        with sqlite3.connect(DB_PATH, timeout=15) as db:  # seit dem Backup vergebene Benutzer-Nummern bleiben verbraucht
            db.execute("UPDATE portal_settings SET value=MAX(CAST(value AS INTEGER), ?) WHERE key='benutzer_nr'",
                       (int(benutzer_nr),))
        db.close()
        wartung.update_kopie_verwerfen()  # passt nicht mehr zum Schlüssel; der Stand von eben ist oben gesichert
        _MODULE_STAND["stand"] = None
        _PL_STAND["stand"] = None
        return sicherung
    finally:
        shutil.rmtree(arbeit, ignore_errors=True)


def _datei_schreiben(name, inhalt):
    pfad = os.path.join(DATA_DIR, name)
    with open(pfad + ".tmp", "wb") as fh:
        fh.write(inhalt)
    os.chmod(pfad + ".tmp", 0o600)
    os.replace(pfad + ".tmp", pfad)


@app.route("/backup")
@login_required("admin")
def backup():
    import tempfile
    from flask import send_file
    art = request.args.get("art")
    if art not in ("komplett", "datenbank"):
        anzahl = get_db().execute("SELECT COUNT(*), COALESCE(SUM(bytes), 0) FROM bilder").fetchone()
        return render_template("backup.html", fotos=anzahl[0], fotos_mb=anzahl[1] / 1024 / 1024,
                               sicherungen=_sicherungen(), behalten=SICHERUNGEN_BEHALTEN,
                               auto=wartung.liste(), acfg=wartung.einstellungen(get_db()),
                               auto_eigener=wartung.ordner()[1], auto_gleich=wartung.gleiches_laufwerk(),
                               auto_optionen=wartung.BEHALTEN_OPTIONEN, auto_monate=wartung.MONATE_BEHALTEN,
                               max_mb=WIEDERHERSTELLEN_MAX_MB,
                               key_aus_env=bool(os.environ.get("ENCRYPTION_KEY")))
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=".backup_", suffix=".tmp")
    os.close(fd)
    try:
        if art == "datenbank":
            _db_snapshot(tmp)
            name, mime = f"haushalt_{TODAY().isoformat()}.db", "application/octet-stream"
            audit("Backup heruntergeladen", detail="nur Datenbank")
        else:
            _komplett_zip(tmp)
            name, mime = _backup_dateiname(), "application/zip"
            audit("Backup heruntergeladen", detail="komplett inkl. Fotos und Schlüssel")
        fh = open(tmp, "rb")  # Datei geöffnet lassen und sofort löschen: Es bleiben keine Reste im Volume liegen
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return send_file(fh, mimetype=mime, as_attachment=True, download_name=name)


@app.route("/backup/sicherung/<datei>")
@login_required("admin")
def backup_sicherung(datei):
    from flask import send_file
    if datei not in {s["datei"] for s in _sicherungen()}:
        abort(404)
    audit("Backup heruntergeladen", detail=f"automatische Sicherung {datei}")
    return send_file(os.path.join(SICHERUNG_DIR, datei), mimetype="application/zip", as_attachment=True,
                     download_name=datei)


@app.route("/backup/wiederherstellen", methods=["POST"])
@login_required("admin")
def backup_wiederherstellen():
    import tempfile
    datei = request.files.get("datei")
    auto = request.form.get("auto")  # eines der automatischen Backups statt einer hochgeladenen Datei
    if auto and auto not in {b["datei"] for b in wartung.liste()}:
        abort(404)
    if (request.form.get("bestaetigung") or "").strip().upper() != "WIEDERHERSTELLEN":
        flash("Zur Sicherheit bitte das Wort WIEDERHERSTELLEN in das Feld tippen.", "error")
        return redirect(url_for("backup"))
    if not auto and (not datei or not datei.filename):
        flash("Bitte die ZIP-Datei des Komplett-Backups auswählen.", "error")
        return redirect(url_for("backup"))
    if not _WIEDERHERSTELLEN_SPERRE.acquire(blocking=False):
        flash("Es wird gerade schon ein Backup eingespielt. Bitte kurz warten.", "error")
        return redirect(url_for("backup"))
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=".upload_", suffix=".zip")
    os.close(fd)
    wer = session.get("user")
    try:
        if auto:
            import shutil
            shutil.copyfile(os.path.join(wartung.ordner()[0], auto), tmp)
        else:
            datei.save(tmp)
        if "db" in g:  # eigene Verbindung schließen, bevor die Datenbank ausgetauscht wird
            g.pop("db").close()
        sicherung = backup_einspielen(tmp)
    except BackupFehler as e:
        audit("Backup wiederherstellen abgelehnt", detail=str(e)[:200])
        flash(f"Backup wurde nicht eingespielt: {e}", "error")
        return redirect(url_for("backup"))
    except Exception as e:  # unerwarteter Fehler (z. B. Speicher voll) – die automatische Sicherung hilft weiter
        app.logger.exception("Wiederherstellen fehlgeschlagen")
        flash(f"Beim Einspielen ist ein Fehler aufgetreten ({type(e).__name__}). Falls unter „Automatische "
              "Sicherungen“ eine neue Sicherung steht, enthält sie den Stand von vorher.", "error")
        return redirect(url_for("backup"))
    finally:
        _WIEDERHERSTELLEN_SPERRE.release()
        if os.path.exists(tmp):
            os.remove(tmp)
    g.pop("_rights", None)
    audit("Backup wiederhergestellt", detail=f"durch {wer}, vorheriger Stand gesichert als {sicherung}")
    session.clear()  # Benutzer und Passwörter kommen jetzt aus dem Backup
    flash("Backup eingespielt. Bitte mit dem Zugang aus dem Backup neu anmelden. Der vorherige Stand liegt "
          f"als „{sicherung}“ unter 💾 Backup → „Automatische Sicherungen“.", "ok")
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Module ein-/ausschalten (Admin)
# --------------------------------------------------------------------------
_MODULE_STAND = {"stand": None}


def _module_aus_db(db):
    row = db.execute("SELECT value FROM portal_settings WHERE key='module_aus'").fetchone()
    if not row:  # noch nie gespeichert → Startauswahl aus docker-compose.yml (MODULES)
        return [m for m in INSTALLED_MODULES if m not in START_MODULES]
    try:
        return [m for m in json.loads(row[0]) if m in INSTALLED_MODULES and m != "core"]
    except ValueError:
        return []


@app.before_request
def sync_modules():
    """Übernimmt Modul-Schalter, die ein anderer Prozess/Thread gespeichert hat."""
    db = get_db()
    row = db.execute("SELECT value FROM portal_settings WHERE key='module_stand'").fetchone()
    stand = row[0] if row else ""
    if stand != _MODULE_STAND["stand"]:
        apply_modules(_module_aus_db(db))
        _MODULE_STAND["stand"] = stand


@app.route("/module", methods=["GET", "POST"])
@login_required("admin")
def modules():
    db = get_db()
    if request.method == "POST":
        alt = set(_module_aus_db(db))
        aus = [m for m in INSTALLED_MODULES if m != "core" and not request.form.get(f"m_{m}")]
        stand = dt.datetime.now().isoformat(timespec="microseconds")
        for k, v in (("module_aus", json.dumps(aus)), ("module_stand", stand)):
            db.execute("INSERT INTO portal_settings (key, value) VALUES (?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        db.commit()
        apply_modules(aus)
        _MODULE_STAND["stand"] = stand
        neu_aus, neu_an = set(aus) - alt, alt - set(aus)
        teile = ([f"ausgeschaltet: {', '.join(MODULES[m]['title'] for m in sorted(neu_aus))}"] if neu_aus else []) + \
                ([f"eingeschaltet: {', '.join(MODULES[m]['title'] for m in sorted(neu_an))}"] if neu_an else [])
        if teile:
            audit("Module geändert", detail="; ".join(teile))
            flash("Module gespeichert – " + "; ".join(teile) + ".", "ok")
        return redirect(url_for("modules"))
    zaehler = {}
    for k, e in ALL_ENTITIES.items():
        try:
            n = db.execute(f"SELECT COUNT(*) FROM {k}").fetchone()[0]
        except sqlite3.Error:
            n = 0
        zaehler.setdefault(e["module"], []).append((e["title"], n))
    return render_template("modules.html", installed=INSTALLED_MODULES, zaehler=zaehler)


# --------------------------------------------------------------------------
# Benutzer, Konto, Protokoll
# --------------------------------------------------------------------------
def _rechte_aus_formular():
    if request.form.get("admin") == "1":
        return "admin", None
    rechte = {m: request.form.get(f"r_{m}", "") for m in PERM_MODULES}
    rechte = {m: v for m, v in rechte.items() if v in ("lesen", "bearbeiten")}
    return "user", json.dumps(rechte)


def _rechte_text(row):
    r = _rights_from_row(row)
    if r["admin"]:
        return "Administrator – alles"
    teile = [f"{MODULES[m]['title'] if m != 'core' else 'Stammdaten'} ({'B' if r['mods'].get(m) == 2 else 'L'})"
             for m in PERM_MODULES if r["mods"].get(m)]
    return ", ".join(teile) or "kein Zugriff"


@app.route("/benutzer", methods=["GET", "POST"])
@login_required("admin")
def users():
    db = get_db()
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        if not u or len(p) < 8:
            flash("Benutzername und Passwort (mind. 8 Zeichen) angeben.", "error")
        elif db.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
            flash("Benutzer existiert bereits.", "error")
        else:
            role, rechte = _rechte_aus_formular()
            pid = to_int(request.form.get("person_id"), None)
            db.execute("INSERT INTO users (id, username, password, role, rechte, person_id, created) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (neue_benutzer_nr(db), u, generate_password_hash(p), role, rechte, pid,
                        dt.datetime.now().isoformat(timespec="seconds")))
            db.commit()
            row = db.execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
            audit("Benutzer angelegt", detail=f"{u}: {_rechte_text(row)}")
            flash(f"Benutzer {u} angelegt.", "ok")
        return redirect(url_for("users"))
    rows = db.execute("SELECT * FROM users ORDER BY username").fetchall()
    ctx = build_context()
    privat_je_nutzer, privat_ohne = private_uebersicht(db)
    return render_template("users.html", privat_je_nutzer=privat_je_nutzer, privat_ohne=privat_ohne,
                           users=[dict(r, rechte_text=_rechte_text(r),
                                                     person=ctx[1]["personen"].get(r["person_id"], ""))
                                                for r in rows],
                           perm_modules=PERM_MODULES, perm_labels=PERM_LABELS, vorlagen=RECHTE_VORLAGEN,
                           personen=ref_options("personen", ctx))


def _private_tabellen():
    return [e for e, ent in ALL_ENTITIES.items() if any(f["name"] == "sichtbarkeit" for f in ent["fields"])]


def private_uebersicht(db):
    """Anzahl „nur für mich“-Einträge je Benutzer (nur Zahlen, keine Inhalte) und ohne gültigen Besitzer."""
    nutzer = {r["id"]: r["username"] for r in db.execute("SELECT id, username FROM users")}
    je_nutzer, ohne = {}, []
    for e in _private_tabellen():
        try:
            rows = db.execute(f"SELECT owner_id, COUNT(*) FROM {e} WHERE sichtbarkeit=? GROUP BY owner_id",
                              (PRIVAT,)).fetchall()
        except sqlite3.OperationalError:
            continue
        for owner, n in rows:
            if owner in nutzer:
                je_nutzer[nutzer[owner]] = je_nutzer.get(nutzer[owner], 0) + n
            else:
                ohne.append(dict(titel=ALL_ENTITIES[e]["title"], anzahl=n))
    return je_nutzer, ohne


@app.route("/benutzer/private-ohne-besitzer", methods=["POST"])
@login_required("admin")
def private_ohne_besitzer():
    """Private Einträge, die niemand mehr sieht (Besitzer fehlt oder gelöscht), wieder auf „gemeinsam“ stellen."""
    db = get_db()
    teile = []
    for e in _private_tabellen():
        try:
            cur = db.execute(f"UPDATE {e} SET sichtbarkeit=? WHERE sichtbarkeit=? AND (owner_id IS NULL OR owner_id "
                             f"NOT IN (SELECT id FROM users))", (SICHTBARKEIT[0], PRIVAT))
        except sqlite3.OperationalError:
            continue
        if cur.rowcount:
            teile.append(f"{ALL_ENTITIES[e]['title']}: {cur.rowcount}")
    db.commit()
    if teile:
        audit("Private Einträge ohne Besitzer auf gemeinsam gestellt", detail=", ".join(teile))
        flash("Wieder sichtbar (gemeinsam): " + ", ".join(teile) + ". Wer sie privat haben möchte, stellt sie "
              "einfach wieder auf „nur für mich“.", "ok")
    else:
        flash("Es gibt keine privaten Einträge ohne Besitzer.", "info")
    return redirect(url_for("users"))


@app.route("/benutzer/<int:uid>", methods=["GET", "POST"])
@login_required("admin")
def user_edit(uid):
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        abort(404)
    if request.method == "POST":
        role, rechte = _rechte_aus_formular()
        admins = db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
        if row["role"] == "admin" and role != "admin" and admins <= 1:
            flash("Der letzte Administrator kann nicht herabgestuft werden.", "error")
        else:
            pid = to_int(request.form.get("person_id"), None)
            email = request.form.get("email", "").strip()
            if email and not mail_modul.gueltige_adresse(email):
                flash("Die E-Mail-Adresse ist ungültig.", "error")
                return redirect(url_for("user_edit", uid=uid))
            db.execute("UPDATE users SET role=?, rechte=?, person_id=?, email=? WHERE id=?",
                       (role, rechte, pid, email or None, uid))
            db.commit()
            if email != (row["email"] or ""):
                audit("E-Mail-Adresse geändert", detail=f"{row['username']}: {email or 'entfernt'}")
            neu = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            audit("Rechte geändert", detail=f"{row['username']}: {_rechte_text(row)} → {_rechte_text(neu)}")
            flash(f"Rechte für {row['username']} gespeichert.", "ok")
            return redirect(url_for("users"))
    r = _rights_from_row(row)
    ctx = build_context()
    return render_template("user_edit.html", u=dict(row), r=r, perm_modules=PERM_MODULES, perm_labels=PERM_LABELS,
                           vorlagen=RECHTE_VORLAGEN, personen=ref_options("personen", ctx))


@app.route("/benutzer/<int:uid>/<action>", methods=["POST"])
@login_required("admin")
def user_action(uid, action):
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        abort(404)
    admins = db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
    if action == "loeschen":
        if row["id"] == session.get("uid"):
            flash("Du kannst dich nicht selbst löschen.", "error")
        elif row["role"] == "admin" and admins <= 1:
            flash("Der letzte Administrator kann nicht gelöscht werden.", "error")
        else:
            db.execute("DELETE FROM users WHERE id=?", (uid,))
            db.execute("DELETE FROM mail_versand WHERE user_id=?", (uid,))
            db.execute("DELETE FROM pw_reset WHERE user_id=?", (uid,))
            db.commit()
            audit("Benutzer gelöscht", detail=row["username"])
            flash("Benutzer gelöscht.", "ok")
    elif action in ("2fa_reset", "passwort") and uid == session.get("uid"):
        # Für sich selbst nur unter „Mein Konto“ – dort wird das aktuelle Passwort verlangt
        flash("Eigenes Passwort und eigene Zwei-Faktor-Anmeldung bitte hier ändern.", "info")
        return redirect(url_for("account"))
    elif action == "2fa_reset":
        db.execute("UPDATE users SET totp_enabled=0, totp_secret=NULL, recovery=NULL WHERE id=?", (uid,))
        db.commit()
        audit("2FA zurückgesetzt", detail=row["username"])
        flash(f"Zwei-Faktor-Anmeldung für {row['username']} zurückgesetzt.", "ok")
    elif action == "passwort":
        p = request.form.get("password", "")
        if len(p) < 8:
            flash("Passwort muss mindestens 8 Zeichen haben.", "error")
        else:
            db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(p), uid))
            db.commit()
            audit("Passwort zurückgesetzt", detail=row["username"])
            flash(f"Passwort für {row['username']} gesetzt.", "ok")
    return redirect(url_for("users"))


@app.route("/konto", methods=["GET", "POST"])
@login_required()
def account():
    if request.method == "POST":
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
        old, new, new2 = (request.form.get(k, "") for k in ("old", "new", "new2"))
        if not check_password_hash(row["password"], old):
            flash("Aktuelles Passwort ist falsch.", "error")
        elif len(new) < 8 or new != new2:
            flash("Neues Passwort: mindestens 8 Zeichen und beide Eingaben gleich.", "error")
        else:
            db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(new), row["id"]))
            db.commit()
            # Diese Sitzung bleibt angemeldet, alle anderen (z. B. am Handy) werden abgemeldet
            session["pwv"] = _pw_version(db.execute("SELECT password FROM users WHERE id=?", (row["id"],)).fetchone())
            g.pop("_rights", None)
            audit("Eigenes Passwort geändert")
            flash("Passwort geändert.", "ok")
    row = get_db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    setup = session.get("totp_neu")
    qr = uri = None
    if setup:
        label = urllib.parse.quote(f"{BRAND_NAME}:{row['username']}")
        uri = f"otpauth://totp/{label}?secret={setup}&issuer={urllib.parse.quote(BRAND_NAME)}&digits=6&period=30"
        qr = _qr_data_uri(uri)
    return render_template("account.html", totp_enabled=bool(row["totp_enabled"]), setup=setup, qr=qr, uri=uri,
                           recovery_left=len(json.loads(row["recovery"] or "[]")) if row["totp_enabled"] else 0,
                           require_2fa=REQUIRE_2FA, **mail_modul.konto_kontext(row))


@app.route("/admin/system")
@login_required("admin")
def system_info():
    import shutil

    def platz(pfad):
        try:
            d = shutil.disk_usage(pfad)
            return f"{d.free / 2**30:.2f} von {d.total / 2**30:.2f} GiB frei"
        except OSError:
            return "Speicherplatz nicht abrufbar"

    try:
        groesse = os.path.getsize(DB_PATH)
        try:
            groesse += os.path.getsize(DB_PATH + "-wal")
        except FileNotFoundError:
            pass
        db_size = f"{groesse / 2**20:.2f} MiB"
    except OSError:
        db_size = "nicht abrufbar"
    return render_template("system.html", version=APP_VERSION, db_size=db_size, space=platz(DATA_DIR),
                           cfg=wartung.einstellungen(get_db()), anzahl=len(wartung.liste()),
                           ziel=platz(wartung.ordner()[0]))


@app.route("/protokoll")
@login_required("admin")
def audit_log():
    q = request.args.get("q", "").strip()
    db = get_db()
    # Private Einträge anderer: Der Vorgang bleibt sichtbar, Namen und Werte nicht (auch nicht über die Suche)
    fremd = {(e, r[0]) for e in _private_tabellen() for r in db.execute(
        f"SELECT id FROM {e} WHERE sichtbarkeit=? AND owner_id IS NOT ?", (PRIVAT, current_uid()))}
    rows = []
    for r in db.execute("SELECT * FROM audit ORDER BY id DESC"):
        r = dict(r)
        if (r["entity"], r["entity_id"]) in fremd:
            r["detail"] = AUDIT_PRIVAT
        if not q or any(q.lower() in str(r[k] or "").lower() for k in ("username", "action", "detail", "entity")):
            rows.append(r)
            if len(rows) >= 1000:
                break
    return render_template("audit.html", rows=rows, q=q)


# --------------------------------------------------------------------------
# Branding: Dateien aus /data/branding überschreiben die mitgelieferten
# --------------------------------------------------------------------------
def _hex(c, fallback):
    c = (c or "").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return _hex(fallback, "#1f5fbf")


def _mix(rgb, target, amount):
    return "#%02x%02x%02x" % tuple(round(a + (b - a) * amount) for a, b in zip(rgb, target))


@app.route("/branding/<name>")
def branding_file(name):
    if name not in BRANDING_FILES:
        abort(404)
    custom = os.path.join(DATA_DIR, "branding", name)
    if os.path.isfile(custom):
        from flask import send_file
        resp = send_file(custom, max_age=3600)
    else:
        resp = app.send_static_file(f"branding/{name}")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.route("/branding.css")
def branding_css():
    p, a = _hex(BRAND_PRIMARY, "#E30613"), _hex(BRAND_ACCENT, "#FCCD1B")
    black, white = (0, 0, 0), (255, 255, 255)
    css = f""":root {{
  --brand: {_mix(p, p, 0)}; --brand-2: {_mix(a, a, 0)};
  --primary: {_mix(p, p, 0)}; --primary-h: {_mix(p, black, .18)}; --link: {_mix(p, black, .38)};
  --brand-soft: rgba({p[0]},{p[1]},{p[2]},.14); --accent-soft: rgba({a[0]},{a[1]},{a[2]},.16);
  --accent: {_mix(a, black, .45)};
}}
html[data-theme="dark"] {{ --link: {_mix(p, white, .35)}; --accent: {_mix(a, a, 0)}; --primary-h: {_mix(p, white, .12)}; }}
@media (prefers-color-scheme: dark) {{
  html[data-theme="auto"] {{ --link: {_mix(p, white, .35)}; --accent: {_mix(a, a, 0)}; --primary-h: {_mix(p, white, .12)}; }}
}}
"""
    return Response(css, mimetype="text/css", headers={"Cache-Control": "public, max-age=300"})


@app.route("/manifest.webmanifest")
def manifest():
    """Angaben für „Zum Home-Bildschirm“: Name, Symbol und Start ohne Browserleiste."""
    symbole = [dict(src=url_for("static", filename=f"branding/app-{n}.png"), sizes=f"{n}x{n}", type="image/png")
               for n in (192, 512)]
    return Response(json.dumps(dict(name=BRAND_NAME, short_name=BRAND_NAME, lang="de", start_url=url_for("dashboard"),
                                    scope=url_for("dashboard"), display="standalone", background_color="#14253d",
                                    theme_color="#14253d", icons=symbole), ensure_ascii=False),
                    mimetype="application/manifest+json", headers={"Cache-Control": "public, max-age=3600"})


@app.route("/health")
def health():
    return "ok"


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, msg="Dafür fehlt deiner Rolle die Berechtigung."), 403


@app.errorhandler(404)
def notfound(_e):
    return render_template("error.html", code=404, msg="Seite oder Datensatz nicht gefunden."), 404


@app.errorhandler(400)
def badreq(e):
    return render_template("error.html", code=400, msg=getattr(e, "description", "Ungültige Anfrage.")), 400




wartung.vor_update(sys.modules[__name__])  # vor jeder Änderung an der Datenbank
mail_modul.register(sys.modules[__name__])
vertrag_extras.register(sys.modules[__name__])
wartung.register(sys.modules[__name__])
eingang.register(sys.modules[__name__])
for _m, _fn in _hook("register"):
    _fn(sys.modules[__name__])
init_db()
if os.environ.get("MAIL_PLANER", "1") != "0":  # täglicher Mailversand, Backup, Papierkorb leeren
    mail_modul.start_planer()
with sqlite3.connect(DB_PATH) as _db:
    apply_modules(_module_aus_db(_db))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), debug=False)
