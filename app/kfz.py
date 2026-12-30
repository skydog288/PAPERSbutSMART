"""
Modul KFZ: Fahrzeuge des Haushalts – beliebig viele pro Person.

- Fahrzeuge mit Halter und Hauptfahrer, Kennzeichen, FIN, Kauf und Restwert, Notfall-Angaben
  (Pannenhilfe, Zweitschlüssel, Fahrzeugbrief) – die erscheinen auch im Notfallordner.
- Fristen: HU/AU, Inspektion nach Datum und/oder km (das Portal schätzt aus den km-Ständen, wann
  die km erreicht sind), Garantieende, Reifenwechsel im Herbst und Frühjahr, zu wenig Profil.
- Werkstatt & Wartung (digitales Scheckheft), Tankbuch mit Verbrauch, Reifensätze mit Lagerort.
- Kosten: Verträge (Versicherung, Leasing, Finanzierung, Schutzbrief) werden über „Gehört zu Fahrzeug“
  verknüpft, dazu Kfz-Steuer, Werkstatt und Tanken → Kosten pro Monat und pro km.

Einbindung in app.py:
  - entities(...)                    → Tabellen (werden in ALL_ENTITIES übernommen)
  - anreichern(ctx)                  → Berechnungen in build_context()
  - fristen(ctx, add)                → Fristen in all_deadlines()
  - after_save(entity, rid, vals)    → km-Stand, HU und Inspektion ins Fahrzeug übernehmen
  - register(sys.modules[__name__])  → Seiten (vor init_db())
"""
import datetime as dt
import math

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MODUL = "kfz"
FAHRZEUGARTEN = ["PKW", "Motorrad / Roller", "Wohnmobil", "Wohnwagen / Anhänger", "Transporter", "E-Bike / Pedelec",
                 "Sonstiges"]
ANTRIEBE = ["Benzin", "Diesel", "Elektro", "Hybrid", "Plug-in-Hybrid", "Gas (LPG / CNG)", "ohne Motor"]
F_STATUS = ["aktiv", "abgemeldet", "verkauft"]
WERKSTATT_ARTEN = ["Inspektion", "HU/AU", "Ölwechsel", "Reparatur", "Unfallreparatur", "Reifen & Räder", "Bremsen",
                   "Batterie", "Pflege & Reinigung", "Zubehör & Umbau", "Sonstiges"]
SAISONS = ["Sommer", "Winter", "Ganzjahr"]
REIFEN_STATUS = ["montiert", "eingelagert", "entsorgt / verkauft"]
MINDESTPROFIL = {"Sommer": 3.0, "Winter": 4.0, "Ganzjahr": 4.0}  # Empfehlung, gesetzlich sind 1,6 mm
REIFENWECHSEL = ["ja", "nein (Ganzjahresreifen)"]
OHNE_VERSICHERUNG = ("E-Bike / Pedelec",)  # brauchen keine Kfz-Haftpflicht

ENTITY_NAMEN = ("fahrzeuge", "kfz_werkstatt", "kfz_tanken", "kfz_reifen")
BELEG_ENTITIES = ("fahrzeuge", "kfz_werkstatt", "kfz_reifen", "kfz_tanken")
BILD_ENTITIES = ("fahrzeuge", "kfz_werkstatt")
CASCADE = {"fahrzeuge": [("kfz_tanken", "fahrzeug_id"), ("kfz_werkstatt", "fahrzeug_id"),
                         ("kfz_reifen", "fahrzeug_id")]}
CASCADE_HINWEIS = {"fahrzeuge": "Tankbuch, Werkstatt-Einträge und Reifen dieses Fahrzeugs werden mitgelöscht. "
                                "Verträge und Termine bleiben erhalten, nur die Zuordnung wird entfernt. "
                                "Tipp: Status „verkauft“ behält die Historie."}
COMPUTED_LABELS = {"_km": "km-Stand", "_naechste_inspektion": "Nächste Inspektion", "_kosten_monat": "Kosten / Monat",
                   "_preis": "Preis / Einheit", "_l100": "Verbrauch / 100 km",
                   "_km_eintrag": "km-Stand", "_reifen_alter": "Alter"}
PAPERLESS_SUCHE = {"fahrzeuge": ("kennzeichen", "fin", "modell"), "kfz_werkstatt": ("werkstatt", "art"),
                   "kfz_reifen": ("hersteller", "bezeichnung"), "kfz_tanken": ("tankstelle",)}


def entities(F, SICHTBARKEIT, PRIVAT_HILFE):
    """Tabellen des Moduls – app.py übernimmt sie in ALL_ENTITIES."""
    sicht = lambda: F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",  # noqa: E731
                      help=PRIVAT_HILFE)
    return {
        "fahrzeuge": dict(
            title="Fahrzeuge", singular="Fahrzeug", icon="🚗", module=MODUL,
            display=["bezeichnung", "kennzeichen"], display_sep=" · ", default_sort="bezeichnung",
            fields=[
                F("bezeichnung", "Bezeichnung", required=True, section="Fahrzeug",
                  placeholder="z. B. Familienauto, VW Golf, Motorrad"),
                F("fahrzeugart", "Art", "select", options=FAHRZEUGARTEN, default="PKW"),
                F("hersteller", "Hersteller", suggest=True, placeholder="z. B. VW, BMW, Skoda"),
                F("modell", "Modell", suggest=True, placeholder="z. B. Golf 8 Variant"),
                F("kennzeichen", "Kennzeichen", placeholder="z. B. AB-CD 123"),
                F("fin", "Fahrzeug-Identnummer (FIN)", help="Steht im Fahrzeugschein unter E"),
                F("antrieb", "Antrieb", "select", options=ANTRIEBE, default="Benzin",
                  help="Bei „Elektro“ rechnet das Tankbuch in kWh statt Liter"),
                F("person_id", "Halter", "ref", ref="personen",
                  help="Auf wen ist das Fahrzeug zugelassen? Eine Person kann mehrere Fahrzeuge haben."),
                F("fahrer_id", "Fährt hauptsächlich", "ref", ref="personen", help="Leer = wie Halter"),
                sicht(),
                F("status", "Status", "select", options=F_STATUS, default="aktiv",
                  help="„verkauft“ oder „abgemeldet“ behält die Historie, erinnert aber an nichts mehr"),
                F("km_stand", "Aktueller km-Stand", "int", km=True, section="km-Stand",
                  help="Wird automatisch höher gesetzt, wenn du im Tankbuch oder bei der Werkstatt einen "
                       "höheren Stand einträgst"),
                F("km_stand_datum", "km-Stand vom", "date"),
                F("hu_bis", "Nächste HU/AU fällig", "date", section="Fristen",
                  help="Monat laut Plakette – am besten den letzten Tag des Monats eintragen"),
                F("hu_intervall", "HU alle … Monate", "int", default="24",
                  help="Meist 24. Bei Neuwagen ist die erste HU nach 36 Monaten."),
                F("naechste_inspektion", "Nächste Inspektion am", "date",
                  help="Laut Serviceheft oder Anzeige im Auto"),
                F("naechste_inspektion_km", "… oder bei km-Stand", "int", km=True,
                  help="Das Portal schätzt aus deinen km-Ständen, wann der Stand erreicht ist"),
                F("inspektion_monate", "Inspektion alle … Monate", "int", default="12",
                  help="Für die automatische Berechnung nach einer Inspektion"),
                F("inspektion_km", "Inspektion alle … km", "int", km=True, placeholder="z. B. 30000"),
                F("garantie_bis", "Garantie bis", "date", help="Herstellergarantie oder Garantieverlängerung"),
                F("reifenwechsel", "An Reifenwechsel erinnern", "select", options=REIFENWECHSEL, default="ja",
                  help="Im Oktober an Winterreifen, im April an Sommerreifen"),
                F("steuer_jahr", "Kfz-Steuer pro Jahr (€)", "money", section="Steuer & Versicherung",
                  help="Steht im Steuerbescheid. Zählt zu den festen Kosten des Fahrzeugs."),
                F("sf_haftpflicht", "Schadenfreiheitsklasse Haftpflicht", placeholder="z. B. SF 12"),
                F("sf_kasko", "Schadenfreiheitsklasse Vollkasko", placeholder="z. B. SF 10"),
                F("fahrleistung_versicherung", "Jährliche Fahrleistung laut Versicherung (km)", "int", km=True,
                  help="Das Portal warnt, wenn ihr deutlich mehr fahrt – sonst droht Ärger im Schadenfall"),
                F("erstzulassung", "Erstzulassung", "date", section="Kauf & Wert"),
                F("kaufdatum", "Gekauft am", "date"),
                F("kaufpreis", "Kaufpreis (€)", "money"),
                F("km_kauf", "km-Stand beim Kauf", "int", km=True),
                F("restwert", "Geschätzter Wert heute (€)", "money",
                  help="z. B. aus einer Online-Bewertung – für den Wertverlust"),
                F("restwert_stand", "Wert geschätzt am", "date"),
                F("verkauft_am", "Verkauft am", "date"),
                F("verkaufspreis", "Verkaufspreis (€)", "money"),
                F("pannenhilfe", "Pannenhilfe / Schutzbrief", section="Im Notfall",
                  placeholder="z. B. Automobilclub – Nummer auf der Mitgliedskarte"),
                F("zweitschluessel", "Zweitschlüssel liegt", placeholder="z. B. Schlüsselkasten im Flur"),
                F("papiere", "Fahrzeugbrief liegt", placeholder="z. B. Ordner „Auto“, Arbeitszimmer",
                  help="Zulassungsbescheinigung Teil II – gehört nicht ins Auto"),
                F("bitwarden", "Bitwarden-Eintrag", "url", placeholder="https://vault.bitwarden.com/#/vault?itemId=…",
                  help="z. B. Zugang zur Hersteller-App. Passwörter selbst gehören nicht ins Portal."),
                F("notiz", "Notiz", "textarea", section="Sonstiges",
                  placeholder="z. B. Reifendruck, Ölsorte, Ausstattung"),
            ],
            list_cols=["bezeichnung", "kennzeichen", "person_id", "_km", "hu_bis", "_naechste_inspektion",
                       "_kosten_monat", "status", "_belege", "_bilder"],
        ),
        "kfz_werkstatt": dict(
            title="Werkstatt & Wartung", singular="Werkstatt-Eintrag", icon="🔧", module=MODUL,
            display=["art", "datum"], display_sep=" · ", default_sort="datum", default_desc=True,
            fields=[
                F("fahrzeug_id", "Fahrzeug", "ref", ref="fahrzeuge", required=True, section="Eintrag"),
                F("datum", "Datum", "date", required=True),
                F("art", "Was wurde gemacht?", "select", options=WERKSTATT_ARTEN, default="Inspektion"),
                F("km_stand", "km-Stand", "int", km=True),
                F("werkstatt", "Werkstatt", suggest=True, placeholder="z. B. Autohaus Muster, freie Werkstatt"),
                F("kosten", "Kosten (€)", "money"),
                F("konto_id", "Bezahlt von", "ref", ref="konten", module="konten"),
                sicht(),
                F("beschreibung", "Arbeiten / Teile", "textarea", rows=4,
                  placeholder="z. B. Ölwechsel, Bremsflüssigkeit, Wischerblätter"),
                F("hu_neu", "Neue HU/AU bis", "date", section="Danach fällig",
                  help="Bei der HU: Monat der neuen Plakette. Leer = automatisch „Datum + HU-Intervall“."),
                F("naechste_inspektion", "Nächste Inspektion am", "date",
                  help="Laut Serviceheft. Leer = automatisch aus den Intervallen beim Fahrzeug."),
                F("naechste_inspektion_km", "… oder bei km-Stand", "int", km=True),
            ],
            list_cols=["datum", "fahrzeug_id", "art", "_km_eintrag", "werkstatt", "kosten", "_belege", "_bilder"],
        ),
        "kfz_tanken": dict(
            title="Tankbuch", singular="Tankvorgang", icon="⛽", module=MODUL,
            display=["datum", "tankstelle"], display_sep=" · ", default_sort="datum", default_desc=True,
            fields=[
                F("fahrzeug_id", "Fahrzeug", "ref", ref="fahrzeuge", required=True),
                F("datum", "Datum", "date", required=True),
                F("km_stand", "km-Stand", "int", km=True, required=True),
                F("menge", "Getankt (Liter bzw. kWh)", "number", required=True),
                F("betrag", "Bezahlt (€)", "money"),
                F("voll", "Vollgetankt bzw. voll geladen?", "select", options=["ja", "nein"], default="ja",
                  help="Der Verbrauch wird immer von voll bis voll berechnet"),
                F("tankstelle", "Tankstelle / Ladesäule", suggest=True),
                sicht(),
                F("notiz", "Notiz"),
            ],
            list_cols=["datum", "fahrzeug_id", "_km_eintrag", "menge", "betrag", "_preis", "_l100"],
        ),
        "kfz_reifen": dict(
            title="Reifen", singular="Reifensatz", icon="🛞", module=MODUL,
            display=["bezeichnung"], display_sep="", default_sort="bezeichnung",
            fields=[
                F("fahrzeug_id", "Fahrzeug", "ref", ref="fahrzeuge", required=True, section="Reifensatz"),
                F("bezeichnung", "Bezeichnung", required=True, placeholder="z. B. Winterreifen auf Alufelgen"),
                F("saison", "Art", "select", options=SAISONS, default="Sommer"),
                F("status", "Wo sind sie?", "select", options=REIFEN_STATUS, default="eingelagert"),
                F("lagerort", "Lagerort", placeholder="z. B. Keller, Reifenhotel beim Autohaus"),
                F("groesse", "Größe", placeholder="z. B. 205/55 R16 91H"),
                F("hersteller", "Hersteller / Modell", suggest=True),
                F("felgen", "Felgen", placeholder="z. B. Stahl, Alu 16 Zoll"),
                F("dot", "DOT-Nummer (Herstellung)", placeholder="z. B. 2323",
                  help="Die letzten 4 Ziffern auf der Reifenflanke: Woche und Jahr, 2323 = Woche 23 im Jahr 2023"),
                F("profil_mm", "Profiltiefe (mm)", "number", section="Zustand",
                  help="Empfehlung: Sommerreifen ab 3 mm, Winterreifen ab 4 mm erneuern"),
                F("profil_datum", "Gemessen am", "date"),
                F("kaufdatum", "Gekauft am", "date"),
                F("kaufpreis", "Kaufpreis (€)", "money"),
                sicht(),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["bezeichnung", "fahrzeug_id", "saison", "status", "groesse", "profil_mm", "_reifen_alter",
                       "lagerort", "_belege"],
        ),
    }


# ---------------------------------------------------------------------------- Hilfsfunktionen
def _f(v):
    return P.to_float(v) or 0.0


def einheit(fz):
    return "kWh" if (fz or {}).get("antrieb") == "Elektro" else "l"


def _zahl(v, stellen=1):
    return f"{v:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def dot_jahr(dot):
    """DOT „2323“ → 2023 (Herstellungsjahr), sonst None."""
    s = "".join(ch for ch in str(dot or "") if ch.isdigit())[-4:]
    if len(s) != 4 or not (1 <= int(s[:2]) <= 53):
        return None
    return 2000 + int(s[2:])


def km_punkte(fz):
    """Alle bekannten km-Stände eines Fahrzeugs als (Datum, km), nach Datum sortiert."""
    pkt = []

    def dazu(d, km):
        d, km = P.parse_date(d), P.to_int(km, None)
        if d and km is not None and km >= 0:
            pkt.append((d, km))
    dazu(fz.get("kaufdatum"), fz.get("km_kauf"))
    dazu(fz.get("km_stand_datum"), fz.get("km_stand"))
    for r in fz.get("_werk", []) + fz.get("_tank", []):
        dazu(r.get("datum"), r.get("km_stand"))
    return sorted(pkt)


def fahrleistung(punkte):
    """Letzter km-Stand und gefahrene km pro Tag (aus etwa dem letzten Jahr), sonst None."""
    if not punkte:
        return None, None, None
    letzte = max(punkte, key=lambda p: (p[1], p[0]))
    frueher = [p for p in punkte if p[0] <= letzte[0] - dt.timedelta(days=30) and p[1] <= letzte[1]]
    if not frueher:
        return letzte[0], letzte[1], None
    im_jahr = [p for p in frueher if p[0] >= letzte[0] - dt.timedelta(days=400)]
    basis = min(im_jahr) if im_jahr else max(frueher)
    tage = (letzte[0] - basis[0]).days
    rate = (letzte[1] - basis[1]) / tage if tage > 0 else None
    return letzte[0], letzte[1], (rate if rate and rate > 0 else None)


def inspektion(fz, heute):
    """Nächste Inspektion: (Datum, geschätzt?) aus Datum und/oder km-Stand – das Frühere zählt."""
    d1 = P.parse_date(fz.get("naechste_inspektion"))
    ziel = P.to_int(fz.get("naechste_inspektion_km"), 0)
    d2 = None
    if ziel and fz.get("_km") is not None:
        if fz["_km"] >= ziel:
            d2 = heute
        elif fz.get("_km_tag"):
            d2 = heute + dt.timedelta(days=int((ziel - fz["_km"]) / fz["_km_tag"]))
    if d1 and (not d2 or d1 <= d2):
        return d1, False
    return d2, d2 is not None


def reifenwechsel(fz, heute):
    """Nächster Reifenwechsel: (Datum, Titel) oder None. Faustregel: von Oktober bis Ostern Winterreifen."""
    if fz.get("reifenwechsel") == REIFENWECHSEL[1] or fz.get("fahrzeugart") in ("E-Bike / Pedelec",
                                                                                  "Wohnwagen / Anhänger"):
        return None
    saetze = [r for r in fz.get("_reifen", []) if r.get("status") != REIFEN_STATUS[2]]
    if any(r.get("saison") == "Ganzjahr" and r.get("status") == "montiert" for r in saetze):
        return None
    herbst, fruehling = dt.date(heute.year, 10, 15), dt.date(heute.year, 4, 15)
    montiert = next((r.get("saison") for r in saetze if r.get("status") == "montiert"), None)
    hat = {r.get("saison") for r in saetze}
    if montiert == "Sommer" and "Winter" in hat:
        d = herbst if heute.month >= 3 else dt.date(heute.year - 1, 10, 15)
        return d, "Winterreifen aufziehen"
    if montiert == "Winter" and "Sommer" in hat:
        d = fruehling if heute.month <= 9 else dt.date(heute.year + 1, 4, 15)
        return d, "Sommerreifen aufziehen"
    if not saetze:  # keine Reifen erfasst: an beide Termine erinnern
        kandidaten = [d for d in (fruehling, herbst, dt.date(heute.year + 1, 4, 15)) if d >= heute]
        d = kandidaten[0]
        return d, ("Winterreifen aufziehen" if d.month == 10 else "Sommerreifen aufziehen")
    return None


def profil_zu_wenig(r):
    mm = P.to_float(r.get("profil_mm"))
    return mm is not None and r.get("status") != REIFEN_STATUS[2] and mm < MINDESTPROFIL.get(r.get("saison"), 3.0)


# ---------------------------------------------------------------------------- Kontext anreichern
def anreichern(ctx):
    data, names, by_id = ctx
    if "fahrzeuge" not in data:
        return
    heute = P.TODAY()
    seit = heute - dt.timedelta(days=365)
    fz_by = by_id.get("fahrzeuge", {})
    for fz in data["fahrzeuge"]:
        fz["_werk"], fz["_tank"], fz["_reifen"], fz["_vertraege"] = [], [], [], []
    for e, key in (("kfz_werkstatt", "_werk"), ("kfz_tanken", "_tank"), ("kfz_reifen", "_reifen")):
        for r in data.get(e, []):
            fz = fz_by.get(r.get("fahrzeug_id"))
            if fz:
                fz[key].append(r)
    for v in data.get("vertraege", []):
        fz = fz_by.get(v.get("fahrzeug_id"))
        if fz and "_vertraege" in fz:  # fehlt, wenn der Benutzer die Fahrzeuge nicht sehen darf
            fz["_vertraege"].append(v)
    # Tankbuch: Verbrauch von voll bis voll, Preis pro Liter bzw. kWh
    for fz in data["fahrzeuge"]:
        tank = sorted(fz["_tank"], key=lambda t: (P.to_int(t.get("km_stand"), 0), t.get("datum") or "", t["id"]))
        voll_km, menge, erste_voll, gesamt_menge, gesamt_km = None, 0.0, None, 0.0, 0
        for t in tank:
            m, km = _f(t.get("menge")), P.to_int(t.get("km_stand"), 0)
            t["_preis"] = _f(t.get("betrag")) / m if m and t.get("betrag") else None
            t["_verbrauch"] = None
            t["_einheit"] = einheit(fz)
            if voll_km is not None:
                menge += m
            if t.get("voll") != "nein":
                if voll_km is not None and km > voll_km:
                    t["_verbrauch"] = menge / (km - voll_km) * 100
                    t["_strecke"], t["_strecke_menge"] = km - voll_km, menge
                    gesamt_menge += menge
                    gesamt_km += km - voll_km
                if erste_voll is None:
                    erste_voll = km
                voll_km, menge = km, 0.0
        fz["_verbrauch"] = gesamt_menge / gesamt_km * 100 if gesamt_km else None
        # km-Stand und Fahrleistung
        datum, km, rate = fahrleistung(km_punkte(fz))
        fz["_km_tag"] = rate
        fz["_km_gemessen"], fz["_km_datum"] = km, datum
        fz["_km"] = km + int(rate * max((heute - datum).days, 0)) if km is not None and rate else km
        fz["_km_jahr"] = rate * 365 if rate else None
        fz["_insp"], fz["_insp_geschaetzt"] = inspektion(fz, heute)
        # Kosten
        aktiv = fz.get("status") == "aktiv"
        fz["_steuer_monat"] = _f(fz.get("steuer_jahr")) / 12 if aktiv else 0.0
        fz["_vertraege_monat"] = sum(v.get("_monat") or 0 for v in fz["_vertraege"])
        fz["_fix_monat"] = fz["_vertraege_monat"] + fz["_steuer_monat"]
        fz["_werk_12"] = sum(_f(r.get("kosten")) for r in fz["_werk"] if seit < (P.parse_date(r.get("datum"))
                                                                                  or dt.date.min) <= heute)
        fz["_tank_12"] = sum(_f(r.get("betrag")) for r in fz["_tank"] if seit < (P.parse_date(r.get("datum"))
                                                                                 or dt.date.min) <= heute)
        fz["_laufend_monat"] = (fz["_werk_12"] + fz["_tank_12"]) / 12 if aktiv else 0.0
        fz["_monat"] = fz["_fix_monat"] + fz["_laufend_monat"]
        fz["_kosten_km"] = fz["_monat"] * 12 / fz["_km_jahr"] if fz["_km_jahr"] and fz["_monat"] else None
        fz["_mehr_als_versichert"] = bool(fz["_km_jahr"] and P.to_int(fz.get("fahrleistung_versicherung"), 0)
                                          and fz["_km_jahr"] > P.to_int(fz.get("fahrleistung_versicherung"), 0) * 1.1)


# ---------------------------------------------------------------------------- Fristen
def fristen(ctx, add):
    data, names, _ = ctx
    heute = P.TODAY()
    fz_name = names.get("fahrzeuge", {})

    def basis(fz, entity="fahrzeuge", row=None):
        return dict(modul=MODUL, bezug=fz_name.get(fz["id"], ""), bezug_entity="fahrzeuge", bezug_id=fz["id"],
                    link_entity=entity, link_id=(row or fz)["id"])

    for fz in data.get("fahrzeuge", []):
        if fz.get("status") != "aktiv":
            continue
        d = P.parse_date(fz.get("hu_bis"))
        if d:
            add(datum=d, titel="HU/AU fällig (TÜV)", art="Fahrzeug", **basis(fz))
        if fz.get("_insp"):
            ziel = P.to_int(fz.get("naechste_inspektion_km"), 0)
            titel = "Inspektion fällig" + (f" (bei {P.fmt_km(ziel)})" if fz["_insp_geschaetzt"] and ziel else "")
            add(datum=fz["_insp"], titel=titel, art="Fahrzeug",
                hinweis="geschätzt" if fz["_insp_geschaetzt"] else None, **basis(fz))
        d = P.parse_date(fz.get("garantie_bis"))
        if d and d >= heute - dt.timedelta(days=30):
            add(datum=d, titel="Garantie endet", art="Fahrzeug",
                hinweis="vorher noch Mängel in der Werkstatt melden", **basis(fz))
        rw = reifenwechsel(fz, heute)
        if rw:
            add(datum=rw[0], titel=rw[1], art="Reifen", **basis(fz))
        for r in fz["_reifen"]:
            d = P.parse_date(r.get("profil_datum"))
            if d and profil_zu_wenig(r):
                add(datum=d, titel=f"Reifen erneuern – {r.get('bezeichnung') or 'Reifensatz'} nur noch "
                                   f"{_zahl(_f(r.get('profil_mm')))} mm Profil", art="Reifen",
                    **basis(fz, "kfz_reifen", r))


# ---------------------------------------------------------------------------- Listen-Spalten
def computed(entity, row, col, ctx):
    if col == "_km":
        km = row.get("_km")
        if km is None:
            return ""
        return ("ca. " if row.get("_km_tag") and row.get("_km_datum") != P.TODAY() else "") + P.fmt_km(km)
    if col == "_naechste_inspektion":
        d = row.get("_insp")
        return (P.fmt_date(d) + (" (ca.)" if row.get("_insp_geschaetzt") else "")) if d else ""
    if col == "_kosten_monat":
        return P.fmt_money(row.get("_monat")) if row.get("_monat") else ""
    if col == "_preis":
        p = row.get("_preis")
        return f"{_zahl(p, 3)} € / {row.get('_einheit') or 'l'}" if p else ""
    if col == "_l100":
        v = row.get("_verbrauch")
        return f"{_zahl(v)} {row.get('_einheit') or 'l'}" if v else ""
    if col == "_km_eintrag":
        return P.fmt_km(row.get("km_stand"))
    if col == "_reifen_alter":
        j = dot_jahr(row.get("dot"))
        if not j:
            return ""
        alter = P.TODAY().year - j
        return f"{alter} Jahre" + (" ⚠" if alter >= 8 else "")
    return None


def tank_summen(rows, alle):
    """Kosten und Kilometer der angezeigten Tankvorgänge (rows). alle: sämtliche sichtbaren Tankvorgänge.
    Kosten pro km: Die erste Füllung zählt nicht mit – sie wurde für Kilometer davor gebraucht bzw. steckt im Startstand."""
    kosten, km, kosten_strecke = sum(_f(r.get("betrag")) for r in rows), 0, 0.0
    autos = {r.get("fahrzeug_id") for r in rows}
    for fid in autos:
        staende = [k for k in (P.to_int(r.get("km_stand"), 0) for r in rows if r.get("fahrzeug_id") == fid) if k]
        if not staende or max(staende) == min(staende):
            continue
        von, bis = min(staende), max(staende)
        km += bis - von
        # alle Füllungen der Strecke, auch wenn der Filter dazwischen welche ausblendet
        kosten_strecke += sum(_f(r.get("betrag")) for r in alle if r.get("fahrzeug_id") == fid
                              and von < P.to_int(r.get("km_stand"), 0) <= bis)
    return dict(kosten=kosten, km=km, je_km=kosten_strecke / km if km and kosten_strecke else None, autos=len(autos))


def list_kacheln(entity, rows, ctx):
    """Summen über der Liste: beim Tankbuch Gesamtkosten, Kilometer und Kosten pro km."""
    if entity != "kfz_tanken" or not rows:
        return None
    s = tank_summen(rows, ctx[0].get("kfz_tanken", []))
    zusammen = f"{s['autos']} Fahrzeuge zusammen" if s["autos"] > 1 else ""
    n = len(rows)
    return [dict(wert=P.fmt_money(s["kosten"]), titel="Gesamtkosten",
                 hinweis=f"{n} Tankvorg{'ang' if n == 1 else 'änge'}" + (f", {zusammen}" if zusammen else "")),
            dict(wert=P.fmt_km(s["km"]) if s["km"] else "–", titel="Gesamtkilometer",
                 hinweis="vom ersten bis zum letzten Tanken" if s["km"] else "ab dem zweiten Tankvorgang"),
            dict(wert=P.fmt_money(s["je_km"]) if s["je_km"] else "–", titel="Kosten pro km",
                 hinweis=f"{P.fmt_money(s['je_km'] * 100)} pro 100 km, ohne die erste Füllung" if s["je_km"]
                 else "ab dem zweiten Tankvorgang")]


def tank_zeitraeume(rows):
    """Kosten, Kilometer und Menge der Tankvorgänge eines Fahrzeugs je Monat und je Jahr, neueste zuerst.
    Die Strecke zwischen zwei Tankvorgängen wird gleichmäßig auf die Tage dazwischen verteilt."""
    monate = {}

    def feld(d):
        return monate.setdefault((d.year, d.month), dict(kosten=0.0, km=0.0, menge=0.0))
    staende = []
    for r in rows:
        d = P.parse_date(r.get("datum"))
        if not d:
            continue
        m = feld(d)
        m["kosten"] += _f(r.get("betrag"))
        m["menge"] += _f(r.get("menge"))
        if P.to_int(r.get("km_stand"), 0):
            staende.append((P.to_int(r["km_stand"], 0), d))
    staende.sort()
    for (km1, d1), (km2, d2) in zip(staende, staende[1:]):
        tage = (d2 - d1).days
        if tage <= 0:
            feld(d2)["km"] += km2 - km1
            continue
        d = d1
        while d < d2:  # Monat für Monat, der Tag des Tankens zählt zur Strecke davor
            ende = min(d2, P.add_months(dt.date(d.year, d.month, 1), 1) - dt.timedelta(days=1))
            if ende == d:  # letzter Tag des Monats: weiter mit dem nächsten Monat
                ende = min(d2, P.add_months(dt.date(d.year, d.month, 1), 2) - dt.timedelta(days=1))
            feld(ende)["km"] += (km2 - km1) * (ende - d).days / tage
            d = ende
    jahre = {}
    for (j, _m), w in monate.items():
        s = jahre.setdefault(j, dict(kosten=0.0, km=0.0, menge=0.0))
        for k in s:
            s[k] += w[k]
    return ([dict(w, titel=f"{P.haushaltsbuch.MONATE[m - 1]} {j}") for (j, m), w in sorted(monate.items(), reverse=True)],
            [dict(w, titel=str(j)) for j, w in sorted(jahre.items(), reverse=True)])


def verlauf_diagramm(punkte, schnitt, stellen, einheit_text):
    """Rechnet Werte (Datum, Zahl) in Bildpunkte für das Liniendiagramm um. Unter zwei Werten: None."""
    punkte = sorted(punkte)[-60:]
    if len(punkte) < 2:
        return None
    breite, links, rechts, oben, unten = 360, 40, 348, 14, 128
    werte = [w for _d, w in punkte] + ([schnitt] if schnitt else [])
    tief, hoch = min(werte), max(werte)
    spanne = (hoch - tief) or abs(hoch) * 0.1 or 1.0
    schritt = next(s for p in range(-3, 6) for s in (10.0 ** p, 2 * 10.0 ** p, 5 * 10.0 ** p) if spanne / s <= 5)
    y0, y1 = math.floor(tief / schritt + 1e-9) * schritt, math.ceil(hoch / schritt - 1e-9) * schritt
    if y1 <= y0:
        y1 = y0 + schritt
    t0, t1 = punkte[0][0], punkte[-1][0]
    tage = (t1 - t0).days or 1

    def x(d, i):
        anteil = (d - t0).days / tage if t1 > t0 else i / (len(punkte) - 1)
        return round(links + anteil * (rechts - links), 1)

    def y(w):
        return round(unten - (w - y0) / (y1 - y0) * (unten - oben), 1)
    achse = max(0, -math.floor(math.log10(schritt) + 1e-9))
    p = [dict(x=x(d, i), y=y(w), datum=P.fmt_date(d), wert=f"{_zahl(w, stellen)} {einheit_text}")
         for i, (d, w) in enumerate(punkte)]
    return dict(breite=breite, links=links, rechts=rechts, unten=unten, oben=oben, punkte=p,
                linie=" ".join(f"{q['x']},{q['y']}" for q in p), von=p[0]["datum"], bis=p[-1]["datum"],
                raster=[dict(y=y(y0 + i * schritt), text=_zahl(y0 + i * schritt, achse))
                        for i in range(round((y1 - y0) / schritt) + 1)],
                schnitt=dict(y=y(schnitt), text=f"Ø {_zahl(schnitt, stellen)} {einheit_text}") if schnitt else None)


def list_auswertung(entity, rows, ctx):
    """Tankbuch: je Fahrzeug Monate, Jahre und der Verlauf von Verbrauch und Preis."""
    if entity != "kfz_tanken" or not rows:
        return None
    autos = {}
    for r in rows:
        autos.setdefault(r.get("fahrzeug_id"), []).append(r)
    out = []
    for fid, eintraege in autos.items():
        e = eintraege[0].get("_einheit") or "l"
        monate, jahre = tank_zeitraeume(eintraege)
        datiert = [(P.parse_date(r.get("datum")), r) for r in eintraege if P.parse_date(r.get("datum"))]
        verbrauch = [(d, r["_verbrauch"]) for d, r in datiert if r.get("_verbrauch")]
        strecke = sum(r["_strecke"] for _d, r in datiert if r.get("_verbrauch"))
        preis = [(d, r["_preis"]) for d, r in datiert if r.get("_preis")]
        menge = sum(_f(r.get("menge")) for _d, r in datiert if r.get("_preis"))
        out.append(dict(
            name=ctx[1].get("fahrzeuge", {}).get(fid, "Fahrzeug"), einheit=e, monate=monate[:12], jahre=jahre,
            mehr_monate=max(len(monate) - 12, 0), diagramme=[
                dict(titel="Verbrauch", was=f"{e} pro 100 km, von voll bis voll", d=verlauf_diagramm(
                    verbrauch, sum(r["_strecke_menge"] for _d, r in datiert if r.get("_verbrauch")) / strecke * 100
                    if strecke else None, 1, e)),
                dict(titel="Strompreis" if e == "kWh" else "Spritpreis", was=f"€ pro {'kWh' if e == 'kWh' else 'Liter'}",
                     d=verlauf_diagramm(preis, sum(_f(r.get("betrag")) for _d, r in datiert if r.get("_preis")) / menge
                                        if menge else None, 3, "€"))]))
    out.sort(key=lambda a: a["name"].lower())
    return dict(vorlage="_tank_auswertung.html", autos=out)


def row_class(entity, row):
    if entity == "fahrzeuge":
        if row.get("status") != "aktiv":
            return "muted"
        tage = [(d - P.TODAY()).days for d in (P.parse_date(row.get("hu_bis")), row.get("_insp")) if d]
        if tage and min(tage) < 0:
            return "danger"
        return "warn" if tage and min(tage) <= P.WARN_DAYS else ""
    if entity == "kfz_reifen":
        if row.get("status") == REIFEN_STATUS[2]:
            return "muted"
        return "warn" if profil_zu_wenig(row) else ""
    if entity in ("kfz_werkstatt", "kfz_tanken"):
        return ""
    return None


# ---------------------------------------------------------------------------- Nach dem Speichern
def after_save(entity, rid, vals):
    """km-Stand, HU und Inspektion aus Tankbuch und Werkstatt ins Fahrzeug übernehmen."""
    if entity not in ("kfz_werkstatt", "kfz_tanken") or not vals.get("fahrzeug_id"):
        return
    from flask import flash
    db = P.get_db()
    fz = db.execute("SELECT * FROM fahrzeuge WHERE id=?", (vals["fahrzeug_id"],)).fetchone()
    if not fz:
        return
    fz = dict(fz)
    if P.row_level("fahrzeuge", fz) < 2:
        return
    neu, hinweise = {}, []
    datum = P.parse_date(vals.get("datum")) or P.TODAY()
    km = P.to_int(vals.get("km_stand"), None)
    km_alt = P.to_int(fz.get("km_stand"), None)
    if km is not None and (km_alt is None or km > km_alt):
        neu.update(km_stand=km, km_stand_datum=datum.isoformat())
    if entity == "kfz_werkstatt":
        hu = P.parse_date(vals.get("hu_neu"))
        if not hu and vals.get("art") == "HU/AU":
            monate = P.to_int(fz.get("hu_intervall"), 24) or 24
            hu = P.add_months(datum, monate)
        alt = P.parse_date(fz.get("hu_bis"))
        if hu and (not alt or hu > alt):
            neu["hu_bis"] = hu.isoformat()
            hinweise.append(f"nächste HU am {P.fmt_date(hu)}")
        insp_d = P.parse_date(vals.get("naechste_inspektion"))
        insp_km = P.to_int(vals.get("naechste_inspektion_km"), None)
        if not insp_d and not insp_km and vals.get("art") == "Inspektion":
            monate, km_int = P.to_int(fz.get("inspektion_monate"), 0), P.to_int(fz.get("inspektion_km"), 0)
            insp_d = P.add_months(datum, monate) if monate else None
            insp_km = km + km_int if km is not None and km_int else None
        if insp_d or insp_km:
            neu["naechste_inspektion"] = insp_d.isoformat() if insp_d else ""
            neu["naechste_inspektion_km"] = insp_km
            hinweise.append("nächste Inspektion " + " oder ".join(
                x for x in ((f"am {P.fmt_date(insp_d)}" if insp_d else ""),
                            (f"bei {P.fmt_km(insp_km)}" if insp_km else "")) if x))
    if not neu:
        return
    now = dt.datetime.now().isoformat(timespec="seconds")
    db.execute(f"UPDATE fahrzeuge SET {', '.join(k + '=?' for k in neu)}, updated=? WHERE id=?",
               list(neu.values()) + [now, fz["id"]])
    db.commit()
    if "km_stand" in neu:
        hinweise.insert(0, f"km-Stand {P.fmt_km(neu['km_stand'])}")
    P.audit("Fahrzeug aktualisiert", "fahrzeuge", fz["id"], "; ".join(hinweise))
    flash(f"Beim Fahrzeug übernommen: {', '.join(hinweise)}.", "info")


# ---------------------------------------------------------------------------- Übersicht / Dashboard
def summen(ctx):
    """Monatliche Fahrzeugkosten für die Übersicht (Verträge zählen dort schon bei den Verträgen)."""
    fz = [f for f in ctx[0].get("fahrzeuge", []) if f.get("status") == "aktiv"]
    steuer = sum(f["_steuer_monat"] for f in fz)
    laufend = sum(f["_laufend_monat"] for f in fz)
    return dict(anzahl=len(fz), steuer=steuer, laufend=laufend, aus=steuer + laufend,
                vertraege=sum(f["_vertraege_monat"] for f in fz), aktiv=bool(steuer or laufend))


def jahreskosten(fz, jahre=3):
    """Werkstatt und Tanken je Kalenderjahr (aktuelles Jahr und die Vorjahre)."""
    heute = P.TODAY()
    out = []
    for j in range(heute.year, heute.year - jahre, -1):
        w = sum(_f(r.get("kosten")) for r in fz["_werk"] if (P.parse_date(r.get("datum")) or dt.date.min).year == j)
        t = sum(_f(r.get("betrag")) for r in fz["_tank"] if (P.parse_date(r.get("datum")) or dt.date.min).year == j)
        if w or t or j == heute.year:
            out.append(dict(jahr=j, werkstatt=w, tanken=t, summe=w + t))
    return out


def detail_extra(entity, row, ctx):
    if entity != "fahrzeuge":
        return None
    heute = P.TODAY()
    kauf = P.parse_date(row.get("kaufdatum"))
    preis, wert = P.to_float(row.get("kaufpreis")), P.to_float(row.get("verkaufspreis") or row.get("restwert"))
    verlust = (preis - wert) if preis and wert is not None else None
    jahre = ((P.parse_date(row.get("verkauft_am")) or P.parse_date(row.get("restwert_stand")) or heute) - kauf).days \
        / 365.25 if kauf else None
    hu = P.parse_date(row.get("hu_bis"))
    vers = [v for v in row["_vertraege"] if P.ist_versicherung(v) and v.get("status") in ("aktiv", "gekündigt")]
    return dict(
        einheit=einheit(row), km_ca=bool(row.get("_km_tag") and row.get("_km_datum") != heute),
        hu=hu, hu_tage=(hu - heute).days if hu else None,
        insp=row.get("_insp"), insp_tage=(row["_insp"] - heute).days if row.get("_insp") else None,
        insp_geschaetzt=row.get("_insp_geschaetzt"), verlust=verlust,
        verlust_jahr=verlust / jahre if verlust is not None and jahre and jahre > 0.5 else None,
        jahreskosten=jahreskosten(row), reifen_wenig=[r for r in row["_reifen"] if profil_zu_wenig(r)],
        montiert=next((r for r in row["_reifen"] if r.get("status") == "montiert"), None),
        reifenwechsel=reifenwechsel(row, heute) if row.get("status") == "aktiv" else None,
        ohne_versicherung=(row.get("status") == "aktiv" and not vers
                           and row.get("fahrzeugart") not in OHNE_VERSICHERUNG),
        versicherungen=vers,
    )


# ---------------------------------------------------------------------------- Notfallordner / Versicherungen
def notfall(ctx):
    out = []
    for fz in sorted(ctx[0].get("fahrzeuge", []), key=lambda f: (f.get("bezeichnung") or "").lower()):
        if fz.get("status") != "aktiv":
            continue
        out.append(dict(fz=fz, vers=[v for v in fz["_vertraege"] if P.ist_versicherung(v)
                                     and v.get("status") in ("aktiv", "gekündigt")]))
    return out


def ohne_versicherung(ctx):
    """Aktive Fahrzeuge (außer E-Bikes), bei denen keine Versicherung verknüpft ist – für den Lückencheck."""
    return [fz for fz in ctx[0].get("fahrzeuge", []) if fz.get("status") == "aktiv"
            and fz.get("fahrzeugart") not in OHNE_VERSICHERUNG
            and not any(P.ist_versicherung(v) and v.get("status") in ("aktiv", "gekündigt") for v in fz["_vertraege"])]


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = portal.app
    from flask import abort, flash, redirect, render_template, request, url_for
    app.jinja_env.filters["km"] = P.fmt_km
    app.jinja_env.filters["zahl"] = lambda v, stellen=1: _zahl(P.to_float(v) or 0.0, stellen)

    def zugriff(level=1):
        P.require_module(MODUL)
        if P.mod_level(MODUL) < level:
            abort(403)

    @app.route("/kfz")
    @P.login_required()
    def kfz_uebersicht():
        zugriff()
        ctx = P.filter_ctx(P.build_context())
        data, names, _ = ctx
        fz = sorted(data.get("fahrzeuge", []), key=lambda f: (f.get("status") != "aktiv",
                                                              (f.get("bezeichnung") or "").lower()))
        fr = [x for x in P.all_deadlines(ctx, MODUL) if x["tage"] is not None and x["tage"] <= P.WARN_DAYS]
        # Termine, die zu einem Fahrzeug gehören, ebenfalls zeigen
        fr += [x for x in P.all_deadlines(ctx, "vertraege") if x.get("bezug_entity") == "fahrzeuge"
               and x["tage"] is not None and x["tage"] <= P.WARN_DAYS]
        fr.sort(key=lambda x: x["datum"])
        return render_template("kfz.html", fahrzeuge=fz, names=names, fristen=fr, s=summen(ctx),
                               today_iso=P.TODAY().isoformat(), heute=P.TODAY(),
                               kann=lambda r: P.row_level("fahrzeuge", r) >= 2)

    @app.route("/kfz/<int:fid>/km", methods=["POST"])
    @P.login_required("editor")
    def kfz_km(fid):
        """km-Stand schnell aktualisieren (z. B. für die geschätzte Inspektion)."""
        zugriff(2)
        db = P.get_db()
        fz = db.execute("SELECT * FROM fahrzeuge WHERE id=?", (fid,)).fetchone()
        if not fz:
            abort(404)
        fz = dict(fz)
        P.need("fahrzeuge", 2, fz)
        km = P.to_int(request.form.get("km", "").replace(".", "").replace(" ", ""), None)
        if km is None or km < 0:
            flash("Bitte einen km-Stand als Zahl eintragen.", "error")
        elif km < (P.to_int(fz.get("km_stand"), 0) or 0):
            flash(f"Der neue Stand ist kleiner als der bisherige ({P.fmt_km(fz.get('km_stand'))}). Zum Korrigieren "
                  "bitte das Fahrzeug bearbeiten.", "error")
        else:
            now = dt.datetime.now().isoformat(timespec="seconds")
            db.execute("UPDATE fahrzeuge SET km_stand=?, km_stand_datum=?, updated=? WHERE id=?",
                       (km, P.TODAY().isoformat(), now, fid))
            db.commit()
            P.audit("km-Stand eingetragen", "fahrzeuge", fid, P.fmt_km(km))
            flash(f"km-Stand {P.fmt_km(km)} gespeichert.", "ok")
        nxt = request.form.get("next", "")
        return redirect(P.intern(nxt) or url_for("kfz_uebersicht"))
