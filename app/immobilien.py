"""
Modul Immobilien: gemietete und vermietete Objekte (und später selbst genutztes Eigentum).

- Objekte mit Rolle („selbst gemietet“, „vermietet“, „selbst genutzt (Eigentum)“), Ansprechpartnern und
  Notfall-Angaben (Haupthahn, Sicherungskasten …) – die erscheinen auch im Notfallordner.
- Mietverträge in beide Richtungen: als Mieter (Ausgabe) und als Vermieter (Einnahme), mit Mieterhöhungen.
- Mieteingänge Soll/Ist pro Monat, Kosten mit Kategorien (umlagefähig ja/nein), Darlehen mit Zinsbindung,
  Zählerstände und Nebenkostenabrechnungen (erhaltene erfassen oder für den Mieter erstellen).
- Jahresübersicht für die Steuererklärung (Anlage V) mit Abschreibung (AfA) – ohne Gewähr, keine Steuerberatung.

Einbindung in app.py:
  - entities(...)                    → Tabellen (werden in ALL_ENTITIES übernommen)
  - anreichern(ctx)                  → Berechnungen in build_context()
  - fristen(ctx, add)                → Fristen in all_deadlines()
  - register(sys.modules[__name__])  → Seiten (vor init_db())
"""
import calendar
import csv
import datetime as dt
import io

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MODUL = "immobilien"
GEMIETET, VERMIETET, EIGEN = "selbst gemietet", "vermietet", "selbst genutzt (Eigentum)"
ROLLEN = [GEMIETET, VERMIETET, EIGEN]
OBJEKTARTEN = ["Einfamilienhaus", "Doppelhaushälfte / Reihenhaus", "Wohnung", "Mehrfamilienhaus", "Garage / Stellplatz",
               "Sonstiges"]
MV_STATUS = ["aktiv", "gekündigt", "beendet"]
MIETARTEN = ["normale Miete", "Staffelmiete", "Indexmiete"]
ZAHLSTATUS = ["bezahlt", "teilweise", "offen", "gemahnt"]
SCHLUESSEL = ["Wohnfläche", "Personen", "Einheiten", "direkt (nur diese Einheit)"]
ZAEHLER = ["Strom", "Gas", "Wasser kalt", "Wasser warm", "Heizung / Wärme", "Öl / Pellets", "Sonstiges"]
NK_ART_ERHALTEN, NK_ART_ERSTELLT = "erhalten (ich bin Mieter)", "erstellt (ich bin Vermieter)"
NK_STATUS = ["offen", "geprüft", "bezahlt / erstattet", "Einwand erhoben"]
DARLEHEN_STATUS = ["läuft", "abbezahlt", "abgelöst"]

# Kostenart, umlagefähig (Betriebskosten nach Betriebskostenverordnung), Gruppe für die Steuer-Übersicht
KOSTENARTEN = [
    ("Grundsteuer", True, "betrieb"),
    ("Wasser & Abwasser", True, "betrieb"),
    ("Heizung & Warmwasser", True, "betrieb"),
    ("Müllabfuhr & Straßenreinigung", True, "betrieb"),
    ("Gebäudereinigung & Ungezieferbekämpfung", True, "betrieb"),
    ("Gartenpflege", True, "betrieb"),
    ("Allgemeinstrom & Beleuchtung", True, "betrieb"),
    ("Schornsteinfeger", True, "betrieb"),
    ("Gebäude- und Haftpflichtversicherung", True, "betrieb"),
    ("Hausmeister", True, "betrieb"),
    ("Wartung (Heizung, Rauchmelder …)", True, "betrieb"),
    ("Sonstige Betriebskosten", True, "betrieb"),
    ("Reparatur & Instandhaltung", False, "erhaltung"),
    ("Schuldzinsen", False, "zinsen"),
    ("Verwaltung & Hausverwaltung", False, "sonstige"),
    ("Bankgebühren & Kontoführung", False, "sonstige"),
    ("Fahrtkosten", False, "sonstige"),
    ("Rechts- & Steuerberatung", False, "sonstige"),
    ("Inserate & Mietersuche", False, "sonstige"),
    ("Sonstige Werbungskosten", False, "sonstige"),
    ("Modernisierung / Anschaffung", False, "pruefen"),
    ("Tilgung (nicht absetzbar)", False, "keine"),
]
KOSTEN_NAMEN = [k for k, _, _ in KOSTENARTEN]
KOSTEN_UMLAGE = {k: u for k, u, _ in KOSTENARTEN}
KOSTEN_GRUPPE = {k: gr for k, _, gr in KOSTENARTEN}
GRUPPEN_TITEL = {"betrieb": "Betriebskosten", "erhaltung": "Erhaltungsaufwand", "zinsen": "Schuldzinsen",
                 "sonstige": "Sonstige Werbungskosten"}
MONATE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
MONATE_LANG = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
               "November", "Dezember"]
OHNE_GEWAEHR = ("Berechnung ohne Gewähr – keine Steuer- oder Rechtsberatung. Bitte mit Steuerberater bzw. "
                "Lohnsteuerhilfe abstimmen.")


def entities(F, SICHTBARKEIT, PRIVAT_HILFE):
    """Tabellen des Moduls – app.py übernimmt sie in ALL_ENTITIES."""
    sicht = lambda: F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",  # noqa: E731
                      help=PRIVAT_HILFE)
    return {
        "immobilien": dict(
            title="Objekte", singular="Immobilie", icon="🏡", module=MODUL,
            display=["bezeichnung"], display_sep="", default_sort="bezeichnung",
            fields=[
                F("bezeichnung", "Bezeichnung", required=True, section="Objekt",
                  placeholder="z. B. Unser Haus, Haus Musterstraße"),
                F("rolle", "Wie nutzt ihr das Objekt?", "select", options=ROLLEN, default=GEMIETET,
                  help="„selbst gemietet“: ihr seid Mieter. „vermietet“: ihr seid Vermieter."),
                F("objektart", "Art", "select", options=OBJEKTARTEN, default="Einfamilienhaus"),
                F("adresse", "Adresse", placeholder="z. B. Musterstraße 1, 12345 Musterstadt"),
                F("person_id", "Eigentümer bzw. Mieter", "ref", ref="personen"),
                F("wohnflaeche", "Wohnfläche (m²)", "number"),
                F("grundstueck", "Grundstück (m²)", "number"),
                F("zimmer", "Zimmer", "number"),
                F("baujahr", "Baujahr", "int"),
                sicht(),
                F("status", "Status", "select", options=["aktiv", "ehemalig"], default="aktiv",
                  help="„ehemalig“ z. B. nach Auszug oder Verkauf – die Historie bleibt erhalten"),
                F("kontakt", "Vermieter / Hausverwaltung", section="Ansprechpartner",
                  placeholder="z. B. Erika Mustermann, Hausverwaltung Muster GmbH"),
                F("kontakt_telefon", "Telefon", "tel"),
                F("kontakt_email", "E-Mail", "email"),
                F("hausmeister", "Hausmeister / Handwerker", placeholder="Name und Telefon"),
                F("notdienst", "Notdienste", placeholder="z. B. Heizung: 0123 456789, Schlüsseldienst: …"),
                F("haupthahn", "Haupthahn Wasser", section="Im Notfall", placeholder="z. B. Keller, Hausanschlussraum"),
                F("sicherungskasten", "Sicherungskasten", placeholder="z. B. Flur EG, links neben der Tür"),
                F("gas_absperrung", "Gas / Heizung abstellen", placeholder="z. B. Gashahn am Zähler, Notschalter Heizung"),
                F("notfall_hinweis", "Weitere Hinweise", "textarea",
                  placeholder="z. B. Ersatzschlüssel bei Nachbarn, Alarmanlage, Wasserstopp"),
                F("kaufdatum", "Kaufdatum", "date", section="Kauf & Steuer",
                  help="Für die Abschreibung (AfA). Nur bei eigenen Objekten."),
                F("kaufpreis", "Kaufpreis (€)", "money"),
                F("kaufnebenkosten", "Kaufnebenkosten (€)", "money",
                  help="Grunderwerbsteuer, Notar, Grundbuch, Makler"),
                F("gebaeudeanteil", "Gebäudeanteil (%)", "number",
                  help="Nur das Gebäude wird abgeschrieben, nicht das Grundstück. Oft 70–85 % – steht im Kaufvertrag "
                       "oder lässt sich mit der Arbeitshilfe des Finanzministeriums ermitteln."),
                F("afa_satz", "Abschreibung (% pro Jahr)", "number", default="2",
                  help="Üblich: 2 % (Fertigstellung 1925–2022), 2,5 % (vor 1925), 3 % (ab 2023)"),
                F("einheiten", "Wohneinheiten", "int", section="Nebenkosten-Umlage",
                  help="Für vermietete Häuser. Leer = 1"),
                F("personen_gesamt", "Bewohner insgesamt", "int",
                  help="Für die Umlage nach Personen. Leer = Summe der Mietverträge"),
                F("energieausweis_bis", "Energieausweis gültig bis", "date", section="Fristen",
                  help="Gilt 10 Jahre. Erscheint als Frist im Kalender."),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["bezeichnung", "rolle", "objektart", "adresse", "_miete", "status", "_belege", "_bilder"],
        ),
        "mietverhaeltnisse": dict(
            title="Mietverträge", singular="Mietvertrag", icon="🔑", module=MODUL,
            display=["partei", "einheit"], display_sep=" · ", default_sort="partei",
            fields=[
                F("immobilie_id", "Objekt", "ref", ref="immobilien", required=True, section="Mietvertrag"),
                F("partei", "Vermieter bzw. Mieter", required=True,
                  placeholder="Wer ist die andere Seite? z. B. Max Mustermann",
                  help="Beim gemieteten Haus der Vermieter, beim vermieteten Objekt der Mieter"),
                F("einheit", "Wohnung / Einheit", placeholder="z. B. EG links – leer, wenn das ganze Haus"),
                F("telefon", "Telefon", "tel"),
                F("email", "E-Mail", "email"),
                sicht(),
                F("status", "Status", "select", options=MV_STATUS, default="aktiv"),
                F("beginn", "Mietbeginn", "date", section="Laufzeit"),
                F("ende", "Endet am", "date", help="Bei Kündigung, Befristung oder Auszug"),
                F("kuendigungsfrist", "Kündigungsfrist", placeholder="z. B. 3 Monate"),
                F("kaltmiete", "Kaltmiete (€ / Monat)", "money", required=True, section="Miete"),
                F("nk_vz", "Nebenkosten-Vorauszahlung (€ / Monat)", "money"),
                F("hk_vz", "Heizkosten-Vorauszahlung (€ / Monat)", "money",
                  help="Leer lassen, wenn in den Nebenkosten enthalten"),
                F("faellig_tag", "Fällig am … des Monats", "int", default="3",
                  help="Üblich: bis zum 3. Werktag"),
                F("konto_id", "Konto", "ref", ref="konten",
                  help="Gemietet: von hier wird die Miete bezahlt. Vermietet: hier geht die Miete ein."),
                F("mietart", "Art der Miete", "select", options=MIETARTEN, default="normale Miete"),
                F("naechste_erhoehung", "Nächste Mieterhöhung / Staffel", "date",
                  help="Erscheint als Frist. Vermietet: frühestens 15 Monate nach der letzten Erhöhung möglich."),
                F("letzte_erhoehung", "Letzte Mieterhöhung", "date"),
                F("kaution", "Kaution (€)", "money", section="Kaution"),
                F("kaution_anlage", "Wie angelegt?", placeholder="z. B. Mietkautionskonto, Sparbuch, Bürgschaft"),
                F("personen", "Bewohner", "int", section="Nebenkosten-Umlage",
                  help="Nur bei vermieteten Objekten: für die Umlage nach Personen"),
                F("flaeche", "Wohnfläche der Einheit (m²)", "number",
                  help="Leer = Wohnfläche des Objekts (ganzes Haus vermietet)"),
                F("mietverlauf", "Mietverlauf", "textarea", rows=4, section="Sonstiges",
                  help="Wird bei „Mieterhöhung erfassen“ automatisch ergänzt"),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["partei", "immobilie_id", "_richtung", "kaltmiete", "_warm", "beginn", "status", "_belege"],
        ),
        "mietzahlungen": dict(
            title="Mieteingänge", singular="Mieteingang", icon="💶", module=MODUL, nav=False,
            display=["monat"], display_sep="", default_sort="monat", default_desc=True,
            fields=[
                F("mietverhaeltnis_id", "Mietvertrag", "ref", ref="mietverhaeltnisse", required=True),
                F("monat", "Monat", "date", required=True, help="Immer der 1. des Monats"),
                F("soll", "Soll (€)", "money"),
                F("ist", "Eingegangen (€)", "money"),
                F("eingegangen_am", "Eingegangen am", "date"),
                F("status", "Status", "select", options=ZAHLSTATUS, default="bezahlt"),
                sicht(),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["monat", "mietverhaeltnis_id", "soll", "ist", "eingegangen_am", "status"],
        ),
        "immo_kosten": dict(
            title="Kosten & Ausgaben", singular="Kostenposition", icon="🧾", module=MODUL,
            display=["kategorie", "beschreibung"], display_sep=" · ", default_sort="datum", default_desc=True,
            fields=[
                F("immobilie_id", "Objekt", "ref", ref="immobilien", required=True, section="Kosten"),
                F("datum", "Bezahlt am", "date", required=True),
                F("kategorie", "Kostenart", "select", options=KOSTEN_NAMEN, default="Grundsteuer"),
                F("betrag", "Betrag (€)", "money", required=True),
                F("beschreibung", "Beschreibung", suggest=True, placeholder="z. B. Grundsteuer Q1, Heizungswartung"),
                F("abrechnungsjahr", "Gehört zum Jahr", "int",
                  help="Für die Nebenkostenabrechnung. Leer = Jahr von „Bezahlt am“"),
                F("umlagefaehig", "Auf Mieter umlegen?", "select", options=["automatisch", "ja", "nein"],
                  default="automatisch", section="Nebenkosten-Umlage",
                  help="„automatisch“: Betriebskosten ja, Reparaturen, Zinsen, Verwaltung usw. nein"),
                F("schluessel", "Verteilen nach", "select", options=SCHLUESSEL, default="Wohnfläche"),
                F("mietverhaeltnis_id", "Nur für Mietvertrag", "ref", ref="mietverhaeltnisse",
                  help="Leer = gilt für das ganze Objekt"),
                F("haushaltsnah", "davon Arbeitslohn / Dienstleistung (€)", "money",
                  help="Für die Steuer (§ 35a): z. B. Hausmeister, Gartenpflege, Handwerker – ohne Material"),
                F("konto_id", "Bezahlt von", "ref", ref="konten"),
                sicht(),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["datum", "immobilie_id", "kategorie", "beschreibung", "betrag", "_umlage", "_belege"],
        ),
        "darlehen": dict(
            title="Darlehen", singular="Darlehen", icon="🏦", module=MODUL,
            display=["bank", "darlehensnummer"], display_sep=" · ", default_sort="bank",
            fields=[
                F("immobilie_id", "Objekt", "ref", ref="immobilien", required=True, section="Darlehen"),
                F("bank", "Bank", required=True, suggest=True),
                F("darlehensnummer", "Darlehensnummer"),
                F("status", "Status", "select", options=DARLEHEN_STATUS, default="läuft"),
                sicht(),
                F("darlehensbetrag", "Darlehensbetrag (€)", "money", section="Konditionen"),
                F("auszahlung", "Ausgezahlt am", "date"),
                F("zinssatz", "Sollzins (% pro Jahr)", "number", placeholder="z. B. 3,45"),
                F("tilgung", "Anfängliche Tilgung (%)", "number"),
                F("rate", "Rate pro Monat (€)", "money", help="Zins + Tilgung"),
                F("zinsbindung_bis", "Zinsbindung bis", "date",
                  help="Ein Jahr vorher erinnert das Portal an die Anschlussfinanzierung"),
                F("restschuld", "Restschuld laut Bank (€)", "money", section="Stand",
                  help="Aus dem letzten Jahreskontoauszug – damit rechnet das Portal weiter"),
                F("restschuld_stand", "Stand vom", "date"),
                F("konto_id", "Rate wird abgebucht von", "ref", ref="konten"),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["bank", "immobilie_id", "zinssatz", "rate", "_restschuld", "zinsbindung_bis", "status", "_belege"],
        ),
        "nk_abrechnungen": dict(
            title="Nebenkostenabrechnungen", singular="Nebenkostenabrechnung", icon="📑", module=MODUL, nav=False,
            display=["bezeichnung"], display_sep="", default_sort="jahr", default_desc=True,
            fields=[
                F("bezeichnung", "Bezeichnung", required=True, section="Abrechnung",
                  placeholder="z. B. Nebenkosten 2025"),
                F("immobilie_id", "Objekt", "ref", ref="immobilien", required=True),
                F("mietverhaeltnis_id", "Mietvertrag", "ref", ref="mietverhaeltnisse"),
                F("art", "Art", "select", options=[NK_ART_ERHALTEN, NK_ART_ERSTELLT], default=NK_ART_ERHALTEN),
                F("jahr", "Abrechnungsjahr", "int", required=True),
                F("zeitraum_von", "Zeitraum von", "date"),
                F("zeitraum_bis", "Zeitraum bis", "date"),
                F("status", "Status", "select", options=NK_STATUS, default="offen"),
                sicht(),
                F("kosten", "Kosten (Anteil) (€)", "money", section="Ergebnis"),
                F("vorauszahlungen", "Vorauszahlungen (€)", "money"),
                F("ergebnis", "Nachzahlung (+) / Guthaben (−) (€)", "money",
                  help="Positiv = Mieter zahlt nach, negativ = Mieter bekommt Geld zurück"),
                F("haushaltsnah", "Haushaltsnahe Dienstleistungen (€)", "money",
                  help="Steht meist auf der Abrechnung (§ 35a) – für die Steuererklärung"),
                F("zugang", "Erhalten bzw. verschickt am", "date",
                  help="Als Mieter: Einwände sind bis 12 Monate nach Erhalt möglich"),
                F("zahlbar_bis", "Nachzahlung fällig am", "date"),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["jahr", "bezeichnung", "immobilie_id", "art", "ergebnis", "status", "_belege"],
        ),
        "zaehlerstaende": dict(
            title="Zählerstände", singular="Zählerstand", icon="📟", module=MODUL, nav=False,
            display=["zaehler", "datum"], display_sep=" · ", default_sort="datum", default_desc=True,
            fields=[
                F("immobilie_id", "Objekt", "ref", ref="immobilien", required=True),
                F("zaehler", "Zähler", "select", options=ZAEHLER, default="Strom"),
                F("zaehlernummer", "Zählernummer", suggest=True),
                F("datum", "Abgelesen am", "date", required=True),
                F("stand", "Stand", "number", required=True),
                F("anlass", "Anlass", "select", options=["Ablesung", "Einzug", "Auszug", "Zählerwechsel"],
                  default="Ablesung"),
                sicht(),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["datum", "immobilie_id", "zaehler", "zaehlernummer", "stand", "_verbrauch", "anlass", "_bilder"],
        ),
    }


ENTITY_NAMEN = ("immobilien", "mietverhaeltnisse", "mietzahlungen", "immo_kosten", "darlehen", "nk_abrechnungen",
                "zaehlerstaende")
BELEG_ENTITIES = ("immobilien", "mietverhaeltnisse", "immo_kosten", "darlehen", "nk_abrechnungen")
BILD_ENTITIES = ("immobilien", "zaehlerstaende")
DETAIL_KEY = "immo"  # Name, unter dem detail_extra() in der Detailseite ankommt
COMPUTED_LABELS = {"_miete": "Miete / Monat", "_richtung": "Richtung", "_warm": "Warmmiete", "_umlage": "Umlage",
                   "_restschuld": "Restschuld (ca.)", "_verbrauch": "Verbrauch seit letzter Ablesung"}
PAPERLESS_SUCHE = {"immobilien": ("adresse", "bezeichnung"), "mietverhaeltnisse": ("partei",),
                   "immo_kosten": ("beschreibung", "kategorie"), "darlehen": ("darlehensnummer", "bank"),
                   "nk_abrechnungen": ("bezeichnung",)}


# ---------------------------------------------------------------------------- Hilfsfunktionen
def _f(v):
    return P.to_float(v) or 0.0


def monat_erster(y, m):
    return dt.date(y, m, 1)


def monat_letzter(y, m):
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def aktiv_zwischen(mv, von, bis):
    """Lief der Mietvertrag (mindestens teilweise) zwischen von und bis?"""
    beginn, ende = P.parse_date(mv.get("beginn")), P.parse_date(mv.get("ende"))
    if mv.get("status") == "beendet" and not ende:
        return False
    if beginn and beginn > bis:
        return False
    return not (ende and ende < von)


def warmmiete(mv):
    return _f(mv.get("kaltmiete")) + _f(mv.get("nk_vz")) + _f(mv.get("hk_vz"))


def monat_soll(mv, y, m):
    return warmmiete(mv) if aktiv_zwischen(mv, monat_erster(y, m), monat_letzter(y, m)) else 0.0


def faellig_am(mv, y, m):
    tag = min(max(P.to_int(mv.get("faellig_tag"), 3) or 3, 1), 28)
    return dt.date(y, m, tag)


def umlagefaehig(k):
    wahl = k.get("umlagefaehig") or "automatisch"
    if wahl == "automatisch":
        return KOSTEN_UMLAGE.get(k.get("kategorie"), False)
    return wahl == "ja"


def kosten_jahr(k):
    j = P.to_int(k.get("abrechnungsjahr"), 0)
    if j:
        return j
    d = P.parse_date(k.get("datum"))
    return d.year if d else None


def rolle_von(ctx, mv):
    obj = ctx[2].get("immobilien", {}).get(mv.get("immobilie_id"))
    return (obj or {}).get("rolle") or ""


# ---------------------------------------------------------------------------- Darlehen
def darlehen_info(d, jahr=None):
    """Schätzt Restschuld heute, Zinsen im Jahr und Restschuld bei Ende der Zinsbindung (Annuitätendarlehen).
    Rechnet ab dem letzten Stand laut Bank (sonst ab Auszahlung) Monat für Monat weiter."""
    heute = P.TODAY()
    jahr = jahr or heute.year
    zins = (P.to_float(d.get("zinssatz")) or 0.0) / 100 / 12
    rate = P.to_float(d.get("rate")) or 0.0
    rest = P.to_float(d.get("restschuld"))
    start = P.parse_date(d.get("restschuld_stand"))
    if rest is None:
        rest, start = P.to_float(d.get("darlehensbetrag")), P.parse_date(d.get("auszahlung"))
    if rest is None or not start or not rate or d.get("status") in ("abbezahlt", "abgelöst"):
        return None
    zb = P.parse_date(d.get("zinsbindung_bis"))
    ende = max(heute, dt.date(jahr, 12, 31), zb or heute)
    res = dict(rest_heute=rest, zinsen_jahr=0.0, tilgung_jahr=0.0, rest_zinsbindung=None, jahr=jahr,
               abbezahlt_am=None, vollstaendig=start < dt.date(jahr, 1, 1))
    monat = P.add_months(dt.date(start.year, start.month, 1), 1)  # erste Rate nach dem Stichtag
    schritte = 0
    while monat <= ende and schritte < 1200:
        z = rest * zins
        t = min(max(rate - z, 0.0), rest)
        if monat.year == jahr:
            res["zinsen_jahr"] += z
            res["tilgung_jahr"] += t
        rest -= t
        if monat <= heute:
            res["rest_heute"] = rest
        if zb and monat <= zb:
            res["rest_zinsbindung"] = rest
        if rest <= 0.005 and not res["abbezahlt_am"]:
            res["abbezahlt_am"] = monat
            rest = 0.0
        monat = P.add_months(monat, 1)
        schritte += 1
    return res


# ---------------------------------------------------------------------------- Kontext anreichern
def anreichern(ctx):
    data, names, by_id = ctx
    if "immobilien" not in data:
        return
    heute = P.TODAY()
    objekte = by_id.get("immobilien", {})
    for o in data["immobilien"]:
        o["_mv"], o["_darlehen"] = [], []
    for mv in data.get("mietverhaeltnisse", []):
        obj = objekte.get(mv.get("immobilie_id"))
        mv["_rolle"] = (obj or {}).get("rolle") or ""
        mv["_einnahme"] = mv["_rolle"] == VERMIETET
        mv["_warm"] = warmmiete(mv)
        mv["_aktiv"] = mv.get("status") != "beendet" and aktiv_zwischen(mv, heute, heute)
        mv["_monat"] = mv["_warm"] if mv["_aktiv"] else 0.0
        if obj:
            obj["_mv"].append(mv)
    for d in data.get("darlehen", []):
        d["_info"] = darlehen_info(d)
        d["_monat"] = (P.to_float(d.get("rate")) or 0.0) if d.get("status") == "läuft" else 0.0
        obj = objekte.get(d.get("immobilie_id"))
        if obj:
            obj["_darlehen"].append(d)
    for k in data.get("immo_kosten", []):
        k["_umlage"] = umlagefaehig(k)
        k["_jahr"] = kosten_jahr(k)
    for o in data["immobilien"]:
        o["_ein"] = sum(mv["_monat"] for mv in o["_mv"] if mv["_einnahme"])
        o["_aus"] = sum(mv["_monat"] for mv in o["_mv"] if not mv["_einnahme"])
        o["_raten"] = sum(d["_monat"] for d in o["_darlehen"])
    # Zählerstände: Verbrauch seit der letzten Ablesung desselben Zählers
    letzte = {}
    for z in sorted(data.get("zaehlerstaende", []), key=lambda z: (z.get("datum") or "", z["id"])):
        key = (z.get("immobilie_id"), z.get("zaehler"), z.get("zaehlernummer") or "")
        stand = P.to_float(z.get("stand"))
        vor = letzte.get(key)
        z["_verbrauch"] = (stand - vor) if stand is not None and vor is not None and z.get("anlass") != "Zählerwechsel" \
            else None
        if stand is not None:
            letzte[key] = stand


def zahlungen_index(data):
    idx = {}
    for z in data.get("mietzahlungen", []):
        if z.get("monat"):
            idx[(z.get("mietverhaeltnis_id"), str(z["monat"])[:7])] = z
    return idx


def offene_mieten(ctx, monate_zurueck=2):
    """Fällige, noch nicht als bezahlt markierte Mieten der vermieteten Objekte (aktueller Monat und davor)."""
    data = ctx[0]
    heute = P.TODAY()
    idx = zahlungen_index(data)
    out = []
    for mv in data.get("mietverhaeltnisse", []):
        if not mv.get("_einnahme") or mv.get("status") == "beendet" and not mv.get("ende"):
            continue
        for k in range(monate_zurueck, -1, -1):
            m = P.add_months(dt.date(heute.year, heute.month, 1), -k)
            soll = monat_soll(mv, m.year, m.month)
            faellig = faellig_am(mv, m.year, m.month)
            z = idx.get((mv["id"], m.isoformat()[:7]))
            if soll and faellig <= heute and (not z or z.get("status") != "bezahlt"):
                out.append(dict(mv=mv, monat=m, faellig=faellig, soll=soll, zahlung=z))
    return out


def kategorie_text(m):
    return f"{MONATE_LANG[m.month - 1]} {m.year}"


# ---------------------------------------------------------------------------- Fristen
def fristen(ctx, add):
    data, names, by_id = ctx
    heute = P.TODAY()
    objekt_name = names.get("immobilien", {})

    def basis(entity, row, bezug_id=None):
        oid = bezug_id if bezug_id is not None else row.get("immobilie_id")
        return dict(modul=MODUL, bezug=objekt_name.get(oid, ""), bezug_entity="immobilien", bezug_id=oid,
                    link_entity=entity, link_id=row["id"])

    for o in data.get("immobilien", []):
        d = P.parse_date(o.get("energieausweis_bis"))
        if d and o.get("status") != "ehemalig":
            add(datum=d, titel="Energieausweis läuft ab", art="Immobilie", **basis("immobilien", o, o["id"]))
    for mv in data.get("mietverhaeltnisse", []):
        if mv.get("status") == "beendet":
            continue
        wer = mv.get("partei") or ""
        d = P.parse_date(mv.get("naechste_erhoehung"))
        if d and mv.get("status") == "aktiv":
            titel = (f"Mieterhöhung möglich bzw. nächste Staffel ({wer})" if mv.get("_einnahme")
                     else "Miete steigt (nächste Staffel / Anpassung)")
            add(datum=d, titel=titel, art="Miete", **basis("mietverhaeltnisse", mv))
        d = P.parse_date(mv.get("ende"))
        if d and d >= heute - dt.timedelta(days=30):
            add(datum=d, titel=f"Mietverhältnis endet ({wer})" if mv.get("_einnahme") else "Mietverhältnis endet – Auszug",
                art="Miete", **basis("mietverhaeltnisse", mv))
    for x in offene_mieten(ctx):
        mv = x["mv"]
        add(datum=x["faellig"], titel=f"Miete {kategorie_text(x['monat'])} noch nicht eingegangen ({mv.get('partei') or ''})",
            art="Miete", **basis("mietverhaeltnisse", mv))
    # Nebenkostenabrechnung für das Vorjahr erstellen (Frist: 12 Monate nach Ende des Abrechnungsjahres)
    vorjahr = heute.year - 1
    erstellt = {(n.get("mietverhaeltnis_id"), P.to_int(n.get("jahr"), 0)) for n in data.get("nk_abrechnungen", [])
                if n.get("art") == NK_ART_ERSTELLT}
    for mv in data.get("mietverhaeltnisse", []):
        if mv.get("_einnahme") and (mv.get("_warm") - _f(mv.get("kaltmiete"))) > 0 and \
                aktiv_zwischen(mv, dt.date(vorjahr, 1, 1), dt.date(vorjahr, 12, 31)) and (mv["id"], vorjahr) not in erstellt:
            add(datum=dt.date(heute.year, 12, 31),
                titel=f"Nebenkostenabrechnung {vorjahr} erstellen und verschicken ({mv.get('partei') or ''})",
                art="Nebenkosten", hinweis="spätestens 12 Monate nach Ende des Abrechnungsjahres",
                **basis("mietverhaeltnisse", mv))
    for n in data.get("nk_abrechnungen", []):
        if n.get("status") in ("bezahlt / erstattet",):
            continue
        d = P.parse_date(n.get("zahlbar_bis"))
        if d and _f(n.get("ergebnis")) > 0 and n.get("status") in ("offen", "geprüft"):
            titel = "Nachzahlung Nebenkosten fällig" if n.get("art") == NK_ART_ERHALTEN \
                else "Nachzahlung vom Mieter fällig"
            add(datum=d, titel=titel, art="Nebenkosten", **basis("nk_abrechnungen", n))
        z = P.parse_date(n.get("zugang"))
        if z and n.get("art") == NK_ART_ERHALTEN and n.get("status") == "offen":
            add(datum=P.add_months(z, 12), titel="Einwände gegen die Nebenkostenabrechnung nur bis heute möglich",
                art="Nebenkosten", hinweis="Abrechnung noch nicht als geprüft markiert", **basis("nk_abrechnungen", n))
    for d_ in data.get("darlehen", []):
        zb = P.parse_date(d_.get("zinsbindung_bis"))
        if not zb or d_.get("status") != "läuft":
            continue
        vor = P.add_months(zb, -12)
        if vor >= heute - dt.timedelta(days=365):
            add(datum=vor, titel=f"Anschlussfinanzierung angehen (Zinsbindung endet {P.fmt_date(zb)})",
                art="Darlehen", **basis("darlehen", d_))
        add(datum=zb, titel="Zinsbindung endet", art="Darlehen", **basis("darlehen", d_))


# ---------------------------------------------------------------------------- Listen-Spalten
def computed(entity, row, col, ctx):
    if col == "_miete":
        if row.get("_ein"):
            return "+ " + P.fmt_money(row["_ein"])
        if row.get("_aus"):
            return "− " + P.fmt_money(row["_aus"])
        return ""
    if col == "_richtung":
        return {VERMIETET: "Einnahme", GEMIETET: "Ausgabe"}.get(row.get("_rolle"), "")
    if col == "_warm":
        return P.fmt_money(row.get("_warm")) if row.get("_warm") else ""
    if col == "_umlage":
        return "umlagefähig" if row.get("_umlage") else ""
    if col == "_restschuld":
        info = row.get("_info")
        return P.fmt_money(info["rest_heute"]) if info else ""
    if col == "_verbrauch":
        v = row.get("_verbrauch")
        return "" if v is None else f"{v:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return None


def row_class(entity, row):
    if entity in ("immobilien",) and row.get("status") == "ehemalig":
        return "muted"
    if entity == "mietverhaeltnisse" and row.get("status") == "beendet":
        return "muted"
    if entity == "darlehen" and row.get("status") != "läuft":
        return "muted"
    if entity == "mietzahlungen":
        return "" if row.get("status") == "bezahlt" else "warn"
    if entity == "nk_abrechnungen" and row.get("status") == "bezahlt / erstattet":
        return "muted"
    return None


# ---------------------------------------------------------------------------- Übersicht / Dashboard
def summen(ctx):
    """Monatliche Beträge für die Übersicht: Mieteinnahmen, eigene Miete, Darlehensraten, laufende Kosten."""
    data = ctx[0]
    heute = P.TODAY()
    objekte = {o["id"]: o for o in data.get("immobilien", [])}
    ein = sum(mv["_monat"] for mv in data.get("mietverhaeltnisse", []) if mv.get("_einnahme"))
    miete = sum(mv["_monat"] for mv in data.get("mietverhaeltnisse", []) if mv.get("_rolle") == GEMIETET)
    raten = sum(d["_monat"] for d in data.get("darlehen", []))
    # Laufende Kosten der eigenen Objekte: Durchschnitt der letzten 12 Monate (Zinsen/Tilgung stecken in der Rate)
    seit = P.add_months(heute, -12)
    kosten, kosten_je = 0.0, {}
    for k in data.get("immo_kosten", []):
        d = P.parse_date(k.get("datum"))
        obj = objekte.get(k.get("immobilie_id"))
        if not d or not (seit < d <= heute) or not obj or obj.get("rolle") == GEMIETET:
            continue
        if KOSTEN_GRUPPE.get(k.get("kategorie")) in ("zinsen", "keine") and obj.get("_darlehen"):
            continue
        kosten += _f(k.get("betrag"))
        kosten_je[obj["id"]] = kosten_je.get(obj["id"], 0.0) + _f(k.get("betrag")) / 12
    kosten /= 12
    doppelt = []
    if miete:
        doppelt += [dict(entity="vertraege", id=v["id"], name=v.get("bezeichnung") or "Vertrag")
                    for v in data.get("vertraege", []) if v.get("kategorie") == "Wohnen & Miete" and v.get("_monat")]
    if ein:
        doppelt += [dict(entity="einkommen", id=e["id"], name=e.get("arbeitgeber") or "Einkommen")
                    for e in data.get("einkommen", []) if e.get("art") == "Mieteinnahmen" and e.get("_monat")]
    return dict(ein=ein, miete=miete, raten=raten, kosten=kosten, aus=miete + raten + kosten,
                offen=offene_mieten(ctx), doppelt=doppelt, kosten_je=kosten_je,
                aktiv=bool(ein or miete or raten or kosten))


# ---------------------------------------------------------------------------- Jahresübersicht (Anlage V)
def afa_jahr(o, jahr):
    kauf = P.parse_date(o.get("kaufdatum"))
    preis = _f(o.get("kaufpreis")) + _f(o.get("kaufnebenkosten"))
    anteil = P.to_float(o.get("gebaeudeanteil"))
    satz = P.to_float(o.get("afa_satz")) or 2.0
    if not kauf or not preis or anteil is None or jahr < kauf.year:
        return None
    basis = preis * anteil / 100
    voll = basis * satz / 100
    bisher = 0.0
    for j in range(kauf.year, jahr):
        bisher += voll * ((13 - kauf.month) / 12 if j == kauf.year else 1)
    betrag = voll * ((13 - kauf.month) / 12 if jahr == kauf.year else 1)
    betrag = max(0.0, min(betrag, basis - bisher))
    return dict(basis=basis, satz=satz, betrag=betrag, anteilig=jahr == kauf.year, monate=13 - kauf.month,
                rest=max(0.0, basis - bisher - betrag))


def jahresuebersicht(ctx, o, jahr):
    data = ctx[0]
    idx = zahlungen_index(data)
    mvs = [mv for mv in o.get("_mv", []) if mv.get("_einnahme")]
    einnahmen, hinweise = [], []
    kalt_summe = umlage_summe = 0.0
    for mv in mvs:
        ist = 0.0
        monate = 0
        erfasst = any((mv["id"], f"{jahr}-{m:02d}") in idx for m in range(1, 13))
        for m in range(1, 13):
            s = monat_soll(mv, jahr, m)
            if not s:
                continue
            monate += 1
            z = idx.get((mv["id"], f"{jahr}-{m:02d}"))
            if erfasst:
                if z and z.get("status") in ("bezahlt", "teilweise"):
                    betrag = P.to_float(z.get("ist"))
                    ist += betrag if betrag is not None else (P.to_float(z.get("soll")) or s)
            else:
                ist += s
        if not monate:
            continue
        warm = warmmiete(mv) or 1
        kalt_anteil = _f(mv.get("kaltmiete")) / warm
        kalt, umlage = ist * kalt_anteil, ist * (1 - kalt_anteil)
        kalt_summe += kalt
        umlage_summe += umlage
        einnahmen.append(dict(mv=mv, kalt=kalt, umlage=umlage, monate=monate, geschaetzt=not erfasst))
        if not erfasst:
            hinweise.append(f"Für {mv.get('partei')} sind {jahr} keine Mieteingänge erfasst – gerechnet wird mit der "
                            f"vereinbarten Miete ({monate} Monate).")
    nk_saldo = 0.0
    for n in data.get("nk_abrechnungen", []):
        z = P.parse_date(n.get("zugang"))
        if n.get("immobilie_id") == o["id"] and n.get("art") == NK_ART_ERSTELLT and z and z.year == jahr:
            nk_saldo += _f(n.get("ergebnis"))
    ein_summe = kalt_summe + umlage_summe + nk_saldo
    # Werbungskosten: was im Jahr bezahlt wurde (Zufluss-/Abflussprinzip)
    gruppen, pruefen, nicht_absetzbar, haushaltsnah = {}, [], [], 0.0
    hat_zinsen = False
    for k in data.get("immo_kosten", []):
        d = P.parse_date(k.get("datum"))
        if k.get("immobilie_id") != o["id"] or not d or d.year != jahr:
            continue
        gr = KOSTEN_GRUPPE.get(k.get("kategorie"), "sonstige")
        if gr == "keine":
            nicht_absetzbar.append(k)
            continue
        if gr == "pruefen":
            pruefen.append(k)
            continue
        hat_zinsen = hat_zinsen or gr == "zinsen"
        zeile = gruppen.setdefault(gr, {}).setdefault(k.get("kategorie"), 0.0)
        gruppen[gr][k.get("kategorie")] = zeile + _f(k.get("betrag"))
    zinsen_geschaetzt = 0.0
    if not hat_zinsen:
        for d_ in o.get("_darlehen", []):
            info = darlehen_info(d_, jahr)
            if info and info["zinsen_jahr"]:
                zinsen_geschaetzt += info["zinsen_jahr"]
        if zinsen_geschaetzt:
            gruppen.setdefault("zinsen", {})["Schuldzinsen (geschätzt aus Darlehen)"] = zinsen_geschaetzt
            hinweise.append("Schuldzinsen sind aus den Darlehensdaten geschätzt. Genauer: den Betrag aus der "
                            "Jahresbescheinigung der Bank als Kosten „Schuldzinsen“ erfassen.")
    wk = [(GRUPPEN_TITEL[g], sorted(gruppen[g].items())) for g in ("betrieb", "erhaltung", "zinsen", "sonstige")
          if g in gruppen]
    wk_summe = sum(b for _, posten in wk for _, b in posten)
    afa = afa_jahr(o, jahr)
    if not afa and o.get("rolle") != GEMIETET:
        hinweise.append("Für die Abschreibung (AfA) fehlen Kaufdatum, Kaufpreis oder Gebäudeanteil beim Objekt.")
    ergebnis = ein_summe - wk_summe - (afa["betrag"] if afa else 0.0)
    # Kennzahlen
    jahreskalt = sum(_f(mv.get("kaltmiete")) * 12 for mv in mvs if mv.get("_aktiv"))
    preis = _f(o.get("kaufpreis"))
    raten = 0.0
    for d_ in o.get("_darlehen", []):
        if d_.get("status") == "läuft":
            raten += _f(d_.get("rate")) * 12
    zinsen_wk = sum(gruppen.get("zinsen", {}).values())
    cashflow = ein_summe - (wk_summe - zinsen_wk) - raten
    if o.get("rolle") != VERMIETET:  # §35a gilt nur für das selbst bewohnte Zuhause
        for k in data.get("immo_kosten", []):
            d = P.parse_date(k.get("datum"))
            if k.get("immobilie_id") == o["id"] and d and d.year == jahr:
                haushaltsnah += _f(k.get("haushaltsnah"))
    nk_erhalten = [n for n in data.get("nk_abrechnungen", []) if n.get("immobilie_id") == o["id"]
                   and n.get("art") == NK_ART_ERHALTEN and P.to_int(n.get("jahr"), 0) == jahr]
    return dict(jahr=jahr, einnahmen=einnahmen, kalt=kalt_summe, umlage=umlage_summe, nk_saldo=nk_saldo,
                ein_summe=ein_summe, wk=wk, wk_summe=wk_summe, afa=afa, ergebnis=ergebnis, pruefen=pruefen,
                nicht_absetzbar=nicht_absetzbar, hinweise=hinweise, jahreskalt=jahreskalt,
                rendite=(jahreskalt / preis * 100) if preis and jahreskalt else None, raten=raten, cashflow=cashflow,
                haushaltsnah=haushaltsnah + (sum(_f(n.get("haushaltsnah")) for n in nk_erhalten)
                                             if o.get("rolle") != VERMIETET else 0.0),
                nk_erhalten=nk_erhalten)


# ---------------------------------------------------------------------------- Nebenkostenabrechnung
def nk_berechnen(ctx, o, mv, jahr, vz_eingabe=None):
    """Nebenkostenabrechnung für einen Mietvertrag und ein Kalenderjahr."""
    data = ctx[0]
    jahr_von, jahr_bis = dt.date(jahr, 1, 1), dt.date(jahr, 12, 31)
    beginn, ende = P.parse_date(mv.get("beginn")), P.parse_date(mv.get("ende"))
    von = max(beginn, jahr_von) if beginn else jahr_von
    bis = min(ende, jahr_bis) if ende else jahr_bis
    tage_jahr = (jahr_bis - jahr_von).days + 1
    tage = max(0, (bis - von).days + 1)
    zeitanteil = tage / tage_jahr
    hinweise = []
    mvs_jahr = [m for m in o.get("_mv", []) if m.get("_einnahme") and aktiv_zwischen(m, jahr_von, jahr_bis)]
    flaeche_ges = P.to_float(o.get("wohnflaeche"))
    flaeche_mv = P.to_float(mv.get("flaeche")) or (flaeche_ges if len(mvs_jahr) <= 1 else None)
    personen_ges = P.to_int(o.get("personen_gesamt"), 0) or sum(P.to_int(m.get("personen"), 0) for m in mvs_jahr)
    personen_mv = P.to_int(mv.get("personen"), 0)
    einheiten = P.to_int(o.get("einheiten"), 0) or max(1, len({(m.get("einheit") or m["id"]) for m in mvs_jahr}))

    def anteil_schluessel(s):
        if s == "Wohnfläche":
            if flaeche_ges and flaeche_mv:
                return flaeche_mv / flaeche_ges, f"{_zahl(flaeche_mv)} von {_zahl(flaeche_ges)} m²"
            return None, "Wohnfläche fehlt"
        if s == "Personen":
            if personen_ges and personen_mv:
                return personen_mv / personen_ges, f"{personen_mv} von {personen_ges} Personen"
            if len(mvs_jahr) <= 1 and not (P.to_int(o.get("personen_gesamt"), 0)):
                return 1.0, "alleinige Nutzung"
            return None, "Bewohnerzahl fehlt"
        if s == "Einheiten":
            return 1 / einheiten, f"1 von {einheiten} Einheiten"
        return 1.0, "direkt zugeordnet"

    posten = {}
    haushaltsnah = 0.0
    for k in data.get("immo_kosten", []):
        if k.get("immobilie_id") != o["id"] or not k.get("_umlage") or k.get("_jahr") != jahr:
            continue
        if k.get("mietverhaeltnis_id") and k.get("mietverhaeltnis_id") != mv["id"]:
            continue
        s = k.get("schluessel") or "Wohnfläche"
        direkt = bool(k.get("mietverhaeltnis_id"))
        anteil, text = (1.0, "direkt zugeordnet") if direkt else anteil_schluessel(s)
        if anteil is None:
            hinweise.append(f"{k.get('kategorie')}: {text} – bitte beim Objekt bzw. Mietvertrag ergänzen. "
                            "Bis dahin nicht berechnet.")
            continue
        za = 1.0 if direkt else zeitanteil
        key = (k.get("kategorie"), text, za)
        p = posten.setdefault(key, dict(kategorie=k.get("kategorie"), schluessel=s if not direkt else "direkt",
                                        text=text, anteil=anteil * za, gesamt=0.0, betrag=0.0, posten=[]))
        p["gesamt"] += _f(k.get("betrag"))
        p["betrag"] += _f(k.get("betrag")) * anteil * za
        p["posten"].append(k)
        haushaltsnah += _f(k.get("haushaltsnah")) * anteil * za
    zeilen = sorted(posten.values(), key=lambda p: KOSTEN_NAMEN.index(p["kategorie"])
                    if p["kategorie"] in KOSTEN_NAMEN else 99)
    kosten = sum(p["betrag"] for p in zeilen)
    vz_monat = _f(mv.get("nk_vz")) + _f(mv.get("hk_vz"))
    monate = sum(1 for m in range(1, 13) if monat_soll(mv, jahr, m))
    vz_vertrag = vz_monat * monate
    vz = vz_eingabe if vz_eingabe is not None else vz_vertrag
    if not zeilen:
        hinweise.append(f"Für {jahr} sind beim Objekt keine umlagefähigen Kosten erfasst. Unter „Kosten & Ausgaben“ "
                        "Grundsteuer, Wasser, Müll, Versicherung usw. eintragen und „Gehört zum Jahr“ beachten.")
    if zeitanteil < 1:
        hinweise.append(f"Mietzeit im Jahr {jahr}: {P.fmt_date(von)} bis {P.fmt_date(bis)} ({tage} von {tage_jahr} "
                        "Tagen) – die Kosten werden anteilig berechnet.")
    return dict(jahr=jahr, von=von, bis=bis, tage=tage, tage_jahr=tage_jahr, zeitanteil=zeitanteil, zeilen=zeilen,
                kosten=kosten, vz=vz, vz_vertrag=vz_vertrag, vz_monat=vz_monat, monate=monate, ergebnis=kosten - vz,
                haushaltsnah=haushaltsnah, hinweise=hinweise, frist=dt.date(jahr + 1, 12, 31))


def _zahl(v):
    return f"{v:g}".replace(".", ",")


# ---------------------------------------------------------------------------- Detailseiten
def detail_extra(entity, row, ctx):
    heute = P.TODAY()
    data = ctx[0]
    if entity == "immobilien":
        ks = [k for k in data.get("immo_kosten", []) if k.get("immobilie_id") == row["id"]]
        jahr_kosten = sum(_f(k.get("betrag")) for k in ks if (P.parse_date(k.get("datum")) or dt.date.min).year
                          == heute.year)
        return dict(art="objekt", rolle=row.get("rolle"), ein=row.get("_ein", 0), aus=row.get("_aus", 0),
                    raten=row.get("_raten", 0), kosten_jahr=jahr_kosten, jahr=heute.year,
                    mvs=[mv for mv in row.get("_mv", []) if mv.get("status") != "beendet"],
                    offen=[x for x in offene_mieten(ctx) if x["mv"].get("immobilie_id") == row["id"]],
                    restschuld=sum(d["_info"]["rest_heute"] for d in row.get("_darlehen", []) if d.get("_info")))
    if entity == "mietverhaeltnisse":
        idx = zahlungen_index(data)
        monate = []
        for k in range(11, -1, -1):
            m = P.add_months(dt.date(heute.year, heute.month, 1), -k)
            soll = monat_soll(row, m.year, m.month)
            z = idx.get((row["id"], m.isoformat()[:7]))
            monate.append(dict(monat=m, label=f"{MONATE[m.month - 1]} {str(m.year)[2:]}", soll=soll, z=z,
                               faellig=faellig_am(row, m.year, m.month) <= heute))
        return dict(art="mietvertrag", einnahme=row.get("_einnahme"), warm=row.get("_warm"), monate=monate,
                    vorjahr=heute.year - 1, heute=heute.isoformat())
    if entity == "darlehen":
        return dict(art="darlehen", info=row.get("_info"))
    return None


# ---------------------------------------------------------------------------- Notfallordner
def notfall(ctx):
    data = ctx[0]
    out = []
    for o in sorted(data.get("immobilien", []), key=lambda o: (o.get("rolle") != GEMIETET, o.get("bezeichnung") or "")):
        if o.get("status") == "ehemalig":
            continue
        out.append(dict(o=o, mvs=[mv for mv in o.get("_mv", []) if mv.get("status") != "beendet"],
                        darlehen=[d for d in o.get("_darlehen", []) if d.get("status") == "läuft"]))
    return out


def versicherungs_hinweise(ctx):
    """Für den Lückencheck: gibt es eigene bzw. vermietete Objekte?"""
    objekte = [o for o in ctx[0].get("immobilien", []) if o.get("status") != "ehemalig"]
    return dict(eigentum=any(o.get("rolle") in (VERMIETET, EIGEN) for o in objekte),
                vermietet=any(o.get("rolle") == VERMIETET for o in objekte),
                gemietet=any(o.get("rolle") == GEMIETET for o in objekte))


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = portal.app
    from flask import Response, abort, flash, redirect, render_template, request, session, url_for

    def zugriff(level=1):
        P.require_module(MODUL)
        if P.mod_level(MODUL) < level:
            abort(403)

    def ctx_laden():
        ctx = P.filter_ctx(P.build_context())
        return ctx

    def objekt_oder_404(ctx, oid):
        o = ctx[2].get("immobilien", {}).get(oid)
        if not o or P.row_level("immobilien", o) < 1:
            abort(404)
        return o

    @app.route("/immobilien")
    @P.login_required()
    def immobilien_uebersicht():
        zugriff()
        ctx = ctx_laden()
        data, names, _ = ctx
        objekte = sorted(data.get("immobilien", []), key=lambda o: (o.get("status") == "ehemalig",
                                                                    ROLLEN.index(o.get("rolle")) if o.get("rolle") in ROLLEN else 9,
                                                                    (o.get("bezeichnung") or "").lower()))
        fr = [x for x in P.all_deadlines(ctx, MODUL) if x["tage"] is not None and x["tage"] <= P.WARN_DAYS]
        return render_template("immobilien.html", objekte=objekte, s=summen(ctx), fristen=fr, names=names,
                               jahr=P.TODAY().year)

    @app.route("/immobilien/mieteingaenge")
    @P.login_required()
    def immobilien_mieteingaenge():
        zugriff()
        ctx = ctx_laden()
        data, names, _ = ctx
        heute = P.TODAY()
        jahr = P.to_int(request.args.get("jahr"), heute.year) or heute.year
        idx = zahlungen_index(data)
        zeilen = []
        for mv in sorted(data.get("mietverhaeltnisse", []), key=lambda m: (names["immobilien"].get(m.get("immobilie_id"), ""),
                                                                           m.get("partei") or "")):
            if not mv.get("_einnahme") or not aktiv_zwischen(mv, dt.date(jahr, 1, 1), dt.date(jahr, 12, 31)):
                continue
            zellen, soll_s, ist_s = [], 0.0, 0.0
            for m in range(1, 13):
                soll = monat_soll(mv, jahr, m)
                z = idx.get((mv["id"], f"{jahr}-{m:02d}"))
                faellig = faellig_am(mv, jahr, m)
                if z:
                    zst = z.get("status") or "offen"
                    ist = P.to_float(z.get("ist"))
                    if ist is None and zst == "bezahlt":
                        ist = P.to_float(z.get("soll")) or soll
                    ist_s += ist or 0.0
                    klasse = {"bezahlt": "ok", "teilweise": "teil"}.get(zst, "offen")
                elif soll and faellig <= heute:
                    zst, klasse = "offen", "offen"
                elif soll:
                    zst, klasse = "kommt noch", "zukunft"
                else:
                    zst, klasse = "", "leer"
                soll_s += soll
                zellen.append(dict(m=m, soll=soll, z=z, status=zst, klasse=klasse, monat=f"{jahr}-{m:02d}",
                                   kann_bearbeiten=P.row_level("mietverhaeltnisse", mv) >= 2))
            zeilen.append(dict(mv=mv, zellen=zellen, soll=soll_s, ist=ist_s))
        return render_template("immo_mieteingaenge.html", zeilen=zeilen, jahr=jahr, names=names, monate=MONATE,
                               heute=heute)

    @app.route("/immobilien/mieteingang", methods=["POST"])
    @P.login_required("editor")
    def immobilien_mieteingang():
        zugriff(2)
        db = P.get_db()
        mid = P.to_int(request.form.get("mv"), 0)
        mv = db.execute("SELECT * FROM mietverhaeltnisse WHERE id=?", (mid,)).fetchone()
        if not mv:
            abort(404)
        mv = dict(mv)
        P.need("mietverhaeltnisse", 2, mv)
        try:
            monat = dt.date.fromisoformat((request.form.get("monat") or "") + "-01")
        except ValueError:
            abort(400, "Ungültiger Monat.")
        aktion = request.form.get("aktion")
        soll = monat_soll(mv, monat.year, monat.month) or warmmiete(mv)
        vorhanden = db.execute("SELECT * FROM mietzahlungen WHERE mietverhaeltnis_id=? AND monat=?",
                               (mid, monat.isoformat())).fetchone()
        now = dt.datetime.now().isoformat(timespec="seconds")
        text = f"{kategorie_text(monat)} – {mv.get('partei') or ''}"
        if aktion == "bezahlt":
            datum = min(faellig_am(mv, monat.year, monat.month), P.TODAY())
            if vorhanden:
                db.execute("UPDATE mietzahlungen SET status='bezahlt', ist=COALESCE(NULLIF(ist,''), soll, ?), "
                           "eingegangen_am=COALESCE(NULLIF(eingegangen_am,''), ?), updated=? WHERE id=?",
                           (f"{soll:.2f}", datum.isoformat(), now, vorhanden["id"]))
            else:
                db.execute("INSERT INTO mietzahlungen (mietverhaeltnis_id, monat, soll, ist, eingegangen_am, status, "
                           "sichtbarkeit, owner_id, created, updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (mid, monat.isoformat(), f"{soll:.2f}", f"{soll:.2f}", datum.isoformat(), "bezahlt",
                            mv.get("sichtbarkeit") or "gemeinsam", session.get("uid"), now, now))
            db.commit()
            P.audit("Miete eingegangen", "mietverhaeltnisse", mid, f"{text}: {P.fmt_money(soll)}")
            flash(f"Miete {text} als eingegangen markiert.", "ok")
        elif aktion == "zuruecksetzen" and vorhanden:
            P.need("mietzahlungen", 2, dict(vorhanden))
            db.execute("DELETE FROM mietzahlungen WHERE id=?", (vorhanden["id"],))
            db.commit()
            P.audit("Mieteingang zurückgesetzt", "mietverhaeltnisse", mid, text)
            flash(f"Mieteingang {text} zurückgesetzt.", "ok")
        nxt = request.form.get("next", "")
        return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//")
                        else url_for("immobilien_mieteingaenge", jahr=monat.year))

    @app.route("/immobilien/mietvertrag/<int:mid>/erhoehung", methods=["POST"])
    @P.login_required("editor")
    def immobilien_erhoehung(mid):
        zugriff(2)
        db = P.get_db()
        mv = db.execute("SELECT * FROM mietverhaeltnisse WHERE id=?", (mid,)).fetchone()
        if not mv:
            abort(404)
        mv = dict(mv)
        P.need("mietverhaeltnisse", 2, mv)
        neu = P.to_float(request.form.get("kaltmiete"))
        ab = P.parse_date(request.form.get("ab"))
        if neu is None or not ab:
            flash("Bitte neue Kaltmiete und Datum angeben.", "error")
            return redirect(url_for("entity_detail", entity="mietverhaeltnisse", rid=mid))
        teile = [f"Kaltmiete {P.fmt_money(mv.get('kaltmiete'))} → {P.fmt_money(neu)}"]
        upd = {"kaltmiete": f"{neu:.2f}", "letzte_erhoehung": ab.isoformat()}
        for feld, label in (("nk_vz", "Nebenkosten"), ("hk_vz", "Heizkosten")):
            v = P.to_float(request.form.get(feld))
            if v is not None and f"{v:.2f}" != (mv.get(feld) or ""):
                teile.append(f"{label} {P.fmt_money(mv.get(feld)) or '0,00 €'} → {P.fmt_money(v)}")
                upd[feld] = f"{v:.2f}"
        naechste = P.parse_date(request.form.get("naechste"))
        upd["naechste_erhoehung"] = naechste.isoformat() if naechste else ""
        grund = (request.form.get("grund") or "").strip()
        zeile = f"ab {P.fmt_date(ab)}: " + ", ".join(teile) + (f" ({grund})" if grund else "")
        upd["mietverlauf"] = ((mv.get("mietverlauf") or "").rstrip() + "\n" + zeile).strip()
        upd["updated"] = dt.datetime.now().isoformat(timespec="seconds")
        db.execute(f"UPDATE mietverhaeltnisse SET {', '.join(k + '=?' for k in upd)} WHERE id=?",
                   list(upd.values()) + [mid])
        db.commit()
        P.audit("Mieterhöhung erfasst", "mietverhaeltnisse", mid, zeile)
        flash("Mieterhöhung gespeichert: " + zeile, "ok")
        return redirect(url_for("entity_detail", entity="mietverhaeltnisse", rid=mid))

    @app.route("/immobilien/<int:oid>/jahr")
    @app.route("/immobilien/<int:oid>/jahr/<int:jahr>")
    @P.login_required()
    def immobilien_jahr(oid, jahr=None):
        zugriff()
        ctx = ctx_laden()
        o = objekt_oder_404(ctx, oid)
        jahr = jahr or P.to_int(request.args.get("jahr"), 0) or P.TODAY().year - 1
        j = jahresuebersicht(ctx, o, jahr)
        if request.args.get("format") == "csv":
            out = io.StringIO()
            out.write("﻿")
            w = csv.writer(out, delimiter=";")
            geld = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
            w.writerow([f"Jahresübersicht {jahr}", ctx[1]["immobilien"][oid]])
            w.writerow([])
            w.writerow(["Einnahmen", "", ""])
            w.writerow(["", "Mieteinnahmen (Kaltmiete)", geld(j["kalt"])])
            w.writerow(["", "Umlagen (Nebenkosten-Vorauszahlungen)", geld(j["umlage"])])
            if j["nk_saldo"]:
                w.writerow(["", "Nachzahlungen / Erstattungen Nebenkosten", geld(j["nk_saldo"])])
            w.writerow(["Summe Einnahmen", "", geld(j["ein_summe"])])
            w.writerow([])
            for titel, posten in j["wk"]:
                for name, betrag in posten:
                    w.writerow([titel, name, geld(betrag)])
            if j["afa"]:
                w.writerow(["Abschreibung (AfA)", f"{_zahl(j['afa']['satz'])} % von {geld(j['afa']['basis'])}",
                            geld(j["afa"]["betrag"])])
            w.writerow(["Summe Werbungskosten", "", geld(j["wk_summe"] + (j["afa"]["betrag"] if j["afa"] else 0))])
            w.writerow([])
            w.writerow(["Ergebnis (Überschuss + / Verlust −)", "", geld(j["ergebnis"])])
            w.writerow([])
            w.writerow([OHNE_GEWAEHR])
            P.audit("Jahresübersicht exportiert", "immobilien", oid, str(jahr))
            return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f"attachment; filename=anlage_v_{jahr}_objekt_{oid}.csv"})
        return render_template("immo_jahr.html", o=o, j=j, jahr=jahr, name=ctx[1]["immobilien"][oid],
                               ohne_gewaehr=OHNE_GEWAEHR, heute=P.TODAY())

    @app.route("/immobilien/mietvertrag/<int:mid>/abrechnung", methods=["GET", "POST"])
    @P.login_required()
    def immobilien_abrechnung(mid):
        zugriff()
        ctx = ctx_laden()
        data, names, by_id = ctx
        mv = by_id.get("mietverhaeltnisse", {}).get(mid)
        if not mv or P.row_level("mietverhaeltnisse", mv) < 1:
            abort(404)
        o = objekt_oder_404(ctx, mv.get("immobilie_id"))
        if not mv.get("_einnahme"):
            flash("Eine Nebenkostenabrechnung erstellt der Vermieter. Für dein gemietetes Haus die erhaltene "
                  "Abrechnung unter „Nebenkostenabrechnungen“ erfassen.", "info")
            return redirect(url_for("entity_edit", entity="nk_abrechnungen", immobilie_id=o["id"],
                                    mietverhaeltnis_id=mid, art=NK_ART_ERHALTEN))
        heute = P.TODAY()
        jahr = P.to_int(request.values.get("jahr"), 0) or heute.year - 1
        vz_eingabe = P.to_float(request.values.get("vz")) if request.values.get("vz") else None
        nk = nk_berechnen(ctx, o, mv, jahr, vz_eingabe)
        vermieter = names.get("personen", {}).get(o.get("person_id"), "")
        if request.method == "POST":
            P.need("mietverhaeltnisse", 2, mv)
            if P.mod_level(MODUL) < 2:
                abort(403)
            db = P.get_db()
            now = dt.datetime.now().isoformat(timespec="seconds")
            zahlbar = P.add_months(heute, 1) if nk["ergebnis"] > 0 else None
            werte = dict(bezeichnung=f"Nebenkosten {jahr} – {mv.get('partei') or ''}", immobilie_id=o["id"],
                         mietverhaeltnis_id=mid, art=NK_ART_ERSTELLT, jahr=jahr, zeitraum_von=nk["von"].isoformat(),
                         zeitraum_bis=nk["bis"].isoformat(), status="offen", kosten=f"{nk['kosten']:.2f}",
                         vorauszahlungen=f"{nk['vz']:.2f}", ergebnis=f"{nk['ergebnis']:.2f}",
                         haushaltsnah=f"{nk['haushaltsnah']:.2f}", zugang=heute.isoformat(),
                         zahlbar_bis=zahlbar.isoformat() if zahlbar else "",
                         sichtbarkeit=mv.get("sichtbarkeit") or "gemeinsam")
            alt = db.execute("SELECT id FROM nk_abrechnungen WHERE mietverhaeltnis_id=? AND jahr=? AND art=?",
                             (mid, jahr, NK_ART_ERSTELLT)).fetchone()
            if alt:
                db.execute(f"UPDATE nk_abrechnungen SET {', '.join(k + '=?' for k in werte)}, updated=? WHERE id=?",
                           list(werte.values()) + [now, alt[0]])
                nid = alt[0]
            else:
                nid = db.execute(f"INSERT INTO nk_abrechnungen ({', '.join(werte)}, owner_id, created, updated) "
                                 f"VALUES ({', '.join('?' * len(werte))}, ?, ?, ?)",
                                 list(werte.values()) + [session.get("uid"), now, now]).lastrowid
            db.commit()
            P.audit("Nebenkostenabrechnung gespeichert", "nk_abrechnungen", nid,
                    f"{werte['bezeichnung']}: {P.fmt_money(nk['ergebnis'])}")
            flash("Abrechnung gespeichert – Ergebnis und Fälligkeit stehen jetzt unter „Nebenkostenabrechnungen“.", "ok")
            return redirect(url_for("immobilien_abrechnung", mid=mid, jahr=jahr,
                                    **({"vz": request.values.get("vz")} if request.values.get("vz") else {})))
        gespeichert = next((n for n in data.get("nk_abrechnungen", []) if n.get("mietverhaeltnis_id") == mid
                            and P.to_int(n.get("jahr"), 0) == jahr and n.get("art") == NK_ART_ERSTELLT), None)
        return render_template("immo_abrechnung.html", o=o, mv=mv, nk=nk, jahr=jahr, vermieter=vermieter,
                               objekt=names["immobilien"][o["id"]], gespeichert=gespeichert, heute=heute,
                               vz_eingabe=request.values.get("vz") or "",
                               kann_speichern=P.row_level("mietverhaeltnisse", mv) >= 2)
