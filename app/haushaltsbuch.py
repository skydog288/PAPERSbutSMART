"""
Modul Haushaltsbuch: variable Ausgaben – was neben den festen Verträgen wirklich ausgegeben wird.

- Umsätze kommen als CSV aus dem Online-Banking, von der Kreditkarte oder von PayPal. Das Portal erkennt die
  Spalten selbst (Datum, Betrag, Empfänger, Verwendungszweck), überspringt vorgemerkte Umsätze und schon
  importierte (auch bei überlappenden Zeiträumen). Ein Import lässt sich komplett rückgängig machen.
- Dazu Umsätze von Hand (z. B. Barzahlungen) mit Foto vom Kassenbon.
- Kategorien per Regel („Text im Empfänger → Kategorie“). Beim Sortieren merkt sich das Portal die Zuordnung
  auf Wunsch als Regel. Abbuchungen von Verträgen werden erkannt (Betrag, Anbieter, Vertragsnummer) und
  zählen nicht doppelt – die stehen schon bei den festen Ausgaben. Umbuchungen zwischen eigenen Konten
  zählen gar nicht.
- Monatsbudget je Kategorie mit Ampel. Monatsübersicht mit Vormonat und Verlauf.
- Startseite: Ø der variablen Ausgaben der letzten drei vollen Monate → „bleibt wirklich übrig“.

Einbindung in app.py: Eintrag in ERWEITERUNGEN (siehe CLAUDE.md).
"""
import csv
import datetime as dt
import hashlib
import io
import re

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MODUL = "haushaltsbuch"
OFFEN = "– noch nicht sortiert –"
FEST = "Verträge & Abos (fest)"
UMBUCHUNG = "Umbuchung (eigene Konten)"
AUSGABE_KAT = ["Lebensmittel & Drogerie", "Restaurant, Café & Lieferdienst", "Tanken, Bahn & Mobilität",
               "Haushalt & Einrichtung", "Kleidung & Schuhe", "Elektronik & Technik", "Gesundheit & Apotheke",
               "Freizeit, Hobby & Sport", "Reisen & Urlaub", "Geschenke & Spenden", "Kinder & Haustiere",
               "Bildung & Bücher", "Bargeld", "Gebühren & Zinsen", "Sonstige Ausgaben"]
EINNAHME_KAT = ["Gehalt & Lohn", "Erstattung & Rückzahlung", "Sonstige Einnahmen"]
KATEGORIEN = [OFFEN] + AUSGABE_KAT + [FEST, UMBUCHUNG] + EINNAHME_KAT
NICHT_VARIABEL = (FEST, UMBUCHUNG, OFFEN)
ARTEN = ["Ausgabe", "Einnahme"]
ZAHLUNGSARTEN = ["Karte", "Lastschrift", "Überweisung", "bar", "PayPal / online", "Sonstiges"]
REGEL_FELDER = ["Empfänger oder Verwendungszweck", "nur Empfänger", "nur Verwendungszweck"]
RICHTUNGEN = ["Ausgaben und Einnahmen", "nur Ausgaben", "nur Einnahmen"]
SCHNITT_MONATE = 3     # Ø für die Startseite: so viele volle Monate zurück
BUDGET_WARN = 0.8      # ab 80 % des Budgets gelb
MAX_ZEILEN = 300       # so viele Umsätze zeigt die normale Liste, der Rest per Suche

ENTITY_NAMEN = ("buchungen", "hb_regeln", "hb_budgets")
BELEG_ENTITIES = ("buchungen",)
BILD_ENTITIES = ("buchungen",)
COMPUTED_LABELS = {"_betrag": "Betrag", "_herkunft": "Herkunft", "_treffer": "Treffer", "_ist_monat": "Diesen Monat"}
PAPERLESS_SUCHE = {"buchungen": ("empfaenger", "zweck")}


def entities(F, SICHTBARKEIT, PRIVAT_HILFE):
    return {
        "buchungen": dict(
            title="Umsätze", singular="Umsatz", icon="🛒", module=MODUL,
            display=["empfaenger", "datum"], display_sep=" · ", default_sort="datum", default_desc=True,
            max_rows=MAX_ZEILEN,
            extra_cols=[("import_id", "INTEGER"), ("import_hash", "TEXT"), ("kat_quelle", "TEXT")],
            fields=[
                F("datum", "Datum", "date", required=True, section="Umsatz"),
                F("betrag", "Betrag (€)", "money", required=True, help="Immer ohne Minus – ob Ausgabe oder Einnahme, "
                                                                       "steht unter „Art“"),
                F("art", "Art", "select", options=ARTEN, default="Ausgabe"),
                F("empfaenger", "Empfänger / Händler", suggest=True, placeholder="z. B. Supermarkt, Bäckerei"),
                F("zweck", "Verwendungszweck", placeholder="z. B. Wocheneinkauf"),
                F("kategorie", "Kategorie", "select", options=KATEGORIEN, default=OFFEN),
                F("konto_id", "Konto / Karte", "ref", ref="konten", module="konten"),
                F("person_id", "Für wen?", "ref", ref="personen",
                  help="Leer = wie beim Konto (Gemeinschaftskonto zählt zum Haushalt)"),
                F("vertrag_id", "Gehört zu Vertrag", "ref", ref="vertraege", module="vertraege",
                  help="Abbuchung eines Vertrags – zählt dann bei den festen Ausgaben, nicht doppelt"),
                F("zahlungsart", "Bezahlt per", "select", options=ZAHLUNGSARTEN, default="Karte"),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
                  help=PRIVAT_HILFE),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["datum", "empfaenger", "kategorie", "_betrag", "konto_id", "_herkunft", "_bilder"],
        ),
        "hb_regeln": dict(
            title="Regeln fürs Sortieren", singular="Regel", icon="🪄", module=MODUL,
            display=["suchbegriff"], display_sep="", default_sort="suchbegriff",
            fields=[
                F("suchbegriff", "Wenn der Text enthält …", required=True, section="Regel",
                  placeholder="z. B. Supermarkt, Tankstelle, Apotheke",
                  help="Groß- und Kleinschreibung egal. Kurz und eindeutig halten, z. B. nur den Namen des Händlers."),
                F("feld", "Suchen in", "select", options=REGEL_FELDER, default=REGEL_FELDER[0]),
                F("kategorie", "… dann Kategorie", "select", options=KATEGORIEN[1:], default=AUSGABE_KAT[0]),
                F("vertrag_id", "… und Vertrag", "ref", ref="vertraege", module="vertraege",
                  help="Optional: Abbuchungen diesem Vertrag zuordnen (Kategorie dann „" + FEST + "“)"),
                F("konto_id", "Nur für Konto", "ref", ref="konten", module="konten", help="Leer = alle Konten"),
                F("richtung", "Gilt für", "select", options=RICHTUNGEN, default=RICHTUNGEN[0]),
                F("reihenfolge", "Reihenfolge", "int",
                  help="Passen mehrere Regeln, gewinnt die kleinere Zahl (danach der längere Suchbegriff)"),
                F("aktiv", "Aktiv", "select", options=["ja", "nein"], default="ja"),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
                  help=PRIVAT_HILFE + " Private Regeln gelten nur beim eigenen Import."),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["suchbegriff", "kategorie", "vertrag_id", "konto_id", "_treffer", "aktiv"],
        ),
        "hb_budgets": dict(
            title="Budgets", singular="Budget", icon="🎯", module=MODUL,
            display=["kategorie"], display_sep="", default_sort="kategorie",
            fields=[
                F("kategorie", "Kategorie", "select", options=AUSGABE_KAT, default=AUSGABE_KAT[0], required=True),
                F("betrag", "Budget pro Monat (€)", "money", required=True),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
                  help=PRIVAT_HILFE),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["kategorie", "betrag", "_ist_monat"],
        ),
        "hb_importe": dict(
            title="Importe", singular="Import", icon="⬆", module=MODUL, nav=False,
            display=["datei"], display_sep="", default_sort="created", default_desc=True,
            fields=[
                F("datei", "Datei"), F("konto_id", "Konto", "ref", ref="konten", module="konten"),
                F("format", "Erkannt als"), F("anzahl", "Neu", "int"), F("doppelt", "Schon vorhanden", "int"),
                F("von", "Von", "date"), F("bis", "Bis", "date"),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam"),
            ],
            list_cols=["datei", "konto_id", "anzahl", "von", "bis"],
        ),
    }


def _f(v):
    return P.to_float(v) or 0.0


# ---------------------------------------------------------------------------- CSV lesen
SYN_DATUM = ["buchungsdatum", "buchungstag", "buchung", "belegdatum", "datum", "transaktionsdatum", "date",
             "wertstellung", "wertstellungsdatum", "wertstellung (valuta)", "valuta"]
SYN_BETRAG = ["betrag (€)", "betrag (eur)", "betrag in eur", "betrag", "umsatz in eur", "umsatz", "brutto",
              "amount", "betrag (euro)"]
SYN_EMPF_AUS = ["zahlungsempfänger*in", "zahlungsempfänger", "zahlungsempfaenger", "empfänger", "empfaenger",
                "beguenstigter/zahlungspflichtiger", "begünstigter/zahlungspflichtiger", "auftraggeber / begünstigter",
                "auftraggeber/empfänger", "auftraggeber/begünstigter", "name", "händler", "beschreibung"]
SYN_EMPF_EIN = ["zahlungspflichtige*r", "zahlungspflichtiger", "auftraggeber", "zahler"]
SYN_ZWECK = ["verwendungszweck", "buchungstext", "betreff", "vorgang", "beschreibung", "umsatztyp", "typ",
             "artikelbezeichnung"]
SYN_STATUS = ["status"]
SYN_REF = ["transaktionscode", "kundenreferenz", "kundenreferenz (end-to-end)", "referenz"]
SYN_WAEHRUNG = ["währung", "waehrung", "currency"]
SYN_TYP = ["typ", "umsatztyp", "vorgang"]
UEBERSPRINGEN = ("vorgemerkt", "ausstehend", "pending", "nicht gebucht", "storniert", "abgelehnt")
UMBUCHUNG_TYPEN = ("bankgutschrift auf paypal", "allgemeine abbuchung", "überweisung auf bankkonto",
                   "einzahlung", "abbuchung vom bankkonto")
DATUM_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{2,4})$|^(\d{4})-(\d{2})-(\d{2})")


def text_aus_bytes(daten):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return daten.decode(enc)
        except UnicodeDecodeError:
            continue
    return daten.decode("latin-1", errors="replace")


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\ufeff", "").strip().strip('"').strip().lower())


def zahl(s):
    """Betrag aus deutscher oder englischer Schreibweise: -1.234,56 · 1234.56 · −12,30 € · +5"""
    s = (s or "").strip().replace("\u2212", "-").replace("\xa0", "").replace(" ", "")
    s = re.sub(r"(€|eur|euro)$", "", s, flags=re.I).strip()
    if not s:
        return None
    neg = s.startswith("-") or s.endswith("-")
    s = s.strip("+-")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def datum(s):
    m = DATUM_RE.match((s or "").strip())
    if not m:
        return None
    try:
        if m.group(4):
            return dt.date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        j = int(m.group(3))
        return dt.date(j + 2000 if j < 100 else j, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _trenner(zeile):
    return max((";", ",", "\t"), key=lambda t: zeile.count(t))


def _spalte(kopf, synonyme):
    for s in synonyme:
        if s in kopf:
            return kopf.index(s)
    return None


def _empf_aus_text(text):
    """Empfänger aus einem Buchungstext wie „Auftraggeber: Muster Markt Buchungstext: …“."""
    m = re.search(r"(?:Auftraggeber|Empf(?:ä|ae)nger|Zahlungsempf(?:ä|ae)nger)\s*:\s*(.+?)(?=\s+(?:Kto/IBAN|IBAN|"
                  r"Buchungstext|Ref\.|BLZ|Kartenzahlung)\b|$)", text or "", re.I)
    return m.group(1).strip() if m else ""


def lese_csv(text):
    """Erkennt Kopfzeile und Spalten. Ergebnis: (beschreibung, umsätze, übersprungen).
    Jeder Umsatz: dict(datum, betrag (mit Vorzeichen), empfaenger, zweck, ref, umbuchung)."""
    zeilen = text.splitlines()
    for i, z in enumerate(zeilen[:40]):
        t = _trenner(z)
        kopf = [_norm(x) for x in next(csv.reader([z], delimiter=t), [])]
        i_d = _spalte(kopf, SYN_DATUM)
        i_b = _spalte(kopf, SYN_BETRAG)
        i_soll, i_haben = _spalte(kopf, ["soll", "soll (eur)"]), _spalte(kopf, ["haben", "haben (eur)"])
        if i_d is not None and (i_b is not None or (i_soll is not None and i_haben is not None)):
            break
    else:
        return None, [], 0
    sp = dict(aus=_spalte(kopf, SYN_EMPF_AUS), ein=_spalte(kopf, SYN_EMPF_EIN), zweck=_spalte(kopf, SYN_ZWECK),
              status=_spalte(kopf, SYN_STATUS), ref=_spalte(kopf, SYN_REF), wae=_spalte(kopf, SYN_WAEHRUNG),
              typ=_spalte(kopf, SYN_TYP))
    if sp["zweck"] in (sp["aus"], sp["ein"]):  # „Beschreibung“ nicht doppelt verwenden
        sp["zweck"] = _spalte([k if j not in (sp["aus"], sp["ein"]) else "" for j, k in enumerate(kopf)], SYN_ZWECK)
    out, skip = [], 0
    for teile in csv.reader(zeilen[i + 1:], delimiter=t):
        if not any(x.strip() for x in teile):
            continue

        def wert(j):
            return teile[j].strip() if j is not None and j < len(teile) else ""
        d = datum(wert(i_d))
        if i_b is not None:
            b = zahl(wert(i_b))
        else:
            b = (zahl(wert(i_haben)) or 0.0) - abs(zahl(wert(i_soll)) or 0.0)
        if not d or b is None:
            skip += 1 if any(x.strip() for x in teile[1:]) else 0
            continue
        if any(w in _norm(wert(sp["status"])) for w in UEBERSPRINGEN) or (
                sp["wae"] is not None and wert(sp["wae"]) and wert(sp["wae"]).upper() not in ("EUR", "€")):
            skip += 1
            continue
        if b == 0:
            continue
        empf = wert(sp["ein"]) if b > 0 and sp["ein"] is not None and wert(sp["ein"]) else wert(sp["aus"])
        if not empf and b > 0:
            empf = wert(sp["aus"])
        zweck = wert(sp["zweck"])
        if not empf:
            empf = _empf_aus_text(zweck)
        typ = _norm(wert(sp["typ"]))
        out.append(dict(datum=d, betrag=b, empfaenger=re.sub(r"\s+", " ", empf)[:200],
                        zweck=re.sub(r"\s+", " ", zweck)[:500], ref=wert(sp["ref"]),
                        umbuchung=any(x in typ for x in UMBUCHUNG_TYPEN)))
    spalten = ", ".join(x for x in (kopf[i_d], kopf[i_b] if i_b is not None else "soll/haben",
                                    kopf[sp["aus"]] if sp["aus"] is not None else "") if x)
    return f"Spalten {spalten}", out, skip


def fingerabdruck(konto_id, u, n):
    """Kennung eines Umsatzes – gleich bei erneutem Import derselben oder einer überlappenden Datei."""
    basis = u["ref"] or "|".join([u["datum"].isoformat(), f"{u['betrag']:.2f}", _norm(u["empfaenger"]),
                                  _norm(u["zweck"])[:120], str(n)])
    return hashlib.sha256(f"{konto_id}|{basis}".encode()).hexdigest()[:32]


# ---------------------------------------------------------------------------- Sortieren
def _regel_passt(r, b, art):
    if r.get("aktiv") == "nein" or not (r.get("suchbegriff") or "").strip():
        return False
    if r.get("konto_id") and r["konto_id"] != b.get("konto_id"):
        return False
    if (r.get("richtung") == "nur Ausgaben" and art != "Ausgabe") or (
            r.get("richtung") == "nur Einnahmen" and art != "Einnahme"):
        return False
    such = _norm(r["suchbegriff"])
    feld = r.get("feld") or REGEL_FELDER[0]
    texte = []
    if feld != "nur Verwendungszweck":
        texte.append(_norm(b.get("empfaenger")))
    if feld != "nur Empfänger":
        texte.append(_norm(b.get("zweck")))
    return any(such in t for t in texte)


def regeln_sortiert(regeln):
    return sorted(regeln, key=lambda r: (P.to_int(r.get("reihenfolge"), 999) if r.get("reihenfolge") not in
                                         (None, "") else 999, -len(r.get("suchbegriff") or "")))


def vertrag_erkennen(b, vertraege):
    """Abbuchung eines Vertrags? Vertrags-/Kundennummer im Text, oder gleicher Betrag + Anbieter im Text."""
    if b.get("art") != "Ausgabe":
        return None
    text = _norm(f"{b.get('empfaenger')} {b.get('zweck')}")
    betrag = _f(b.get("betrag"))
    for v in vertraege:
        if v.get("status") not in ("aktiv", "gekündigt"):
            continue
        if v.get("konto_id") and b.get("konto_id") and v["konto_id"] != b["konto_id"]:
            continue
        for nr in (v.get("vertragsnummer"), v.get("kundennummer")):
            nr = _norm(nr).replace(" ", "")
            if len(nr) >= 5 and nr in text.replace(" ", ""):
                return v
        anbieter = [w for w in re.split(r"[\s,.\-/&]+", _norm(v.get("anbieter"))) if len(w) >= 4
                    and w not in ("gmbh", "versicherung", "bank", "stadtwerke", "deutsche", "online")]
        beitrag = _f(v.get("beitrag"))
        if anbieter and beitrag and abs(beitrag - betrag) < 0.01 and any(w in text for w in anbieter):
            return v
    return None


def sortieren(b, regeln, vertraege, einkommen=()):
    """(kategorie, vertrag_id, quelle) für einen Umsatz."""
    art = b.get("art") or "Ausgabe"
    if b.get("_umbuchung"):
        return UMBUCHUNG, None, "erkannt"
    for r in regeln:
        if _regel_passt(r, b, art):
            if r.get("vertrag_id"):
                return FEST, r["vertrag_id"], "regel"
            return r.get("kategorie") or OFFEN, None, "regel"
    v = vertrag_erkennen(b, vertraege)
    if v:
        return FEST, v["id"], "vertrag"
    if art == "Einnahme":
        text = _norm(b.get("empfaenger"))
        for e in einkommen:
            w = _norm(e.get("arbeitgeber"))
            if len(w) >= 4 and (w in text or (text and text in w)):
                return "Gehalt & Lohn", None, "erkannt"
    return OFFEN, None, ""


def regeln_anwenden(nur_offen=True):
    """Regeln auf vorhandene Umsätze anwenden (von Hand sortierte bleiben, wie sie sind). Anzahl geänderter."""
    db = P.get_db()
    regeln = regeln_sortiert(P.load_all("hb_regeln"))
    vertraege = P.load_all("vertraege") if "vertraege" in P.ENABLED_MODULES else []
    einkommen = P.load_all("einkommen") if "einkommen" in P.ENABLED_MODULES else []
    n = 0
    for b in P.load_all("buchungen"):
        if b.get("kat_quelle") == "hand" or P.row_level("buchungen", b) < 2:
            continue
        if nur_offen and (b.get("kategorie") or OFFEN) != OFFEN:
            continue
        kat, vid, quelle = sortieren(b, regeln, vertraege, einkommen)
        if (kat, vid) != (b.get("kategorie"), b.get("vertrag_id")) and (kat != OFFEN or not nur_offen):
            db.execute("UPDATE buchungen SET kategorie=?, vertrag_id=?, kat_quelle=? WHERE id=?",
                       (kat, vid, quelle, b["id"]))
            n += 1
    db.commit()
    return n


def importieren(text, konto_id, sichtbarkeit, dateiname):
    """Liest eine CSV-Datei ein. Ergebnis-dict mit neu, doppelt, übersprungen, format, import_id."""
    beschreibung, umsaetze, skip = lese_csv(text)
    if beschreibung is None:
        return dict(fehler="In der Datei wurde keine Kopfzeile mit Datum und Betrag gefunden. Bitte den Export als "
                           "CSV-Datei aus dem Online-Banking verwenden.")
    db = P.get_db()
    vorhanden = {r[0] for r in db.execute("SELECT import_hash FROM buchungen WHERE konto_id IS ? AND import_hash "
                                          "IS NOT NULL", (konto_id,))}
    regeln = regeln_sortiert(P.load_all("hb_regeln"))
    vertraege = P.load_all("vertraege") if "vertraege" in P.ENABLED_MODULES else []
    einkommen = P.load_all("einkommen") if "einkommen" in P.ENABLED_MODULES else []
    konto = db.execute("SELECT kontoart FROM konten WHERE id=?", (konto_id,)).fetchone() if konto_id else None
    zahlungsart = "PayPal / online" if konto and konto[0] == "PayPal / Online" else (
        "Karte" if konto and konto[0] == "Kreditkarte" else "Lastschrift")
    now = dt.datetime.now().isoformat(timespec="seconds")
    uid = P.current_uid()
    zaehler, neu, doppelt = {}, [], 0
    for u in umsaetze:
        key = (u["datum"], round(u["betrag"], 2), _norm(u["empfaenger"]), _norm(u["zweck"]))
        zaehler[key] = zaehler.get(key, 0) + 1
        h = fingerabdruck(konto_id, u, zaehler[key])
        if h in vorhanden:
            doppelt += 1
            continue
        vorhanden.add(h)
        b = dict(datum=u["datum"].isoformat(), betrag=f"{abs(u['betrag']):.2f}",
                 art="Ausgabe" if u["betrag"] < 0 else "Einnahme", empfaenger=u["empfaenger"], zweck=u["zweck"],
                 konto_id=konto_id, _umbuchung=u["umbuchung"])
        b["kategorie"], b["vertrag_id"], b["kat_quelle"] = sortieren(b, regeln, vertraege, einkommen)
        b["import_hash"] = h
        neu.append(b)
    cur = db.execute("INSERT INTO hb_importe (datei, konto_id, format, anzahl, doppelt, von, bis, sichtbarkeit, "
                     "owner_id, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (dateiname[:200], konto_id, beschreibung[:200], len(neu), doppelt,
                      min((b["datum"] for b in neu), default=""), max((b["datum"] for b in neu), default=""),
                      sichtbarkeit, uid, now, now))
    iid = cur.lastrowid
    for b in neu:
        db.execute("INSERT INTO buchungen (datum, betrag, art, empfaenger, zweck, kategorie, konto_id, vertrag_id, "
                   "zahlungsart, sichtbarkeit, import_id, import_hash, kat_quelle, owner_id, created, updated) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (b["datum"], b["betrag"], b["art"], b["empfaenger"], b["zweck"], b["kategorie"], konto_id,
                    b["vertrag_id"], zahlungsart, sichtbarkeit, iid, b["import_hash"], b["kat_quelle"], uid, now,
                    now))
    db.commit()
    return dict(neu=len(neu), doppelt=doppelt, skip=skip, format=beschreibung, import_id=iid,
                offen=sum(1 for b in neu if b["kategorie"] == OFFEN),
                vertraege=sum(1 for b in neu if b["vertrag_id"]))


# ---------------------------------------------------------------------------- Rechnen
def monat_von(d):
    return (d.year, d.month)


def monat_minus(ym, n):
    y, m = ym
    m -= n
    while m < 1:
        m += 12
        y -= 1
    return y, m


def anreichern(ctx):
    data, _names, by_id = ctx
    konten = by_id.get("konten", {})
    for b in data.get("buchungen", []):
        d = P.parse_date(b.get("datum"))
        b["_d"] = d
        b["_ym"] = monat_von(d) if d else None
        betrag = _f(b.get("betrag"))
        b["_wert"] = -betrag if b.get("art") != "Einnahme" else betrag
        kat = b.get("kategorie") or OFFEN
        # variabel: alles außer Verträgen, Umbuchungen und Einnahme-Kategorien. Erstattungen in einer
        # Ausgaben-Kategorie (z. B. Rücksendung) verringern die Ausgaben dieser Kategorie.
        b["_variabel"] = -b["_wert"] if kat not in NICHT_VARIABEL and kat not in EINNAHME_KAT \
            and not b.get("vertrag_id") else 0.0
        if kat == OFFEN and b.get("art") == "Ausgabe" and not b.get("vertrag_id"):
            b["_variabel"] = betrag  # noch nicht sortiert, zählt aber schon mit
        k = konten.get(b.get("konto_id")) or {}
        b["_personen"] = ({b["person_id"]} if b.get("person_id") else
                          {p for p in (k.get("person_id"), k.get("person2_id")) if p})
    regeln = data.get("hb_regeln", [])
    if regeln:
        for r in regeln:
            r["_treffer"] = 0
        sortiert = regeln_sortiert(regeln)
        for b in data.get("buchungen", []):
            if b.get("kat_quelle") == "regel":
                for r in sortiert:
                    if _regel_passt(r, b, b.get("art") or "Ausgabe"):
                        r["_treffer"] += 1
                        break


def monat_summen(buchungen, ym):
    kat, ein, fest, offen = {}, 0.0, 0.0, 0
    for b in buchungen:
        if b.get("_ym") != ym:
            continue
        k = b.get("kategorie") or OFFEN
        if b["_variabel"]:
            kat[k] = kat.get(k, 0.0) + b["_variabel"]
        if b.get("art") == "Einnahme" and (k in EINNAHME_KAT or k == OFFEN):
            ein += _f(b.get("betrag"))
        if b.get("vertrag_id") or k == FEST:
            fest += -b["_wert"]
        if k == OFFEN:
            offen += 1
    return dict(kat=kat, variabel=sum(kat.values()), ein=ein, fest=fest, offen=offen)


def schnitt(buchungen, heute=None, personen_filter=None):
    """Ø variable Ausgaben pro Monat über die letzten vollen Monate, in denen es Umsätze gibt."""
    heute = heute or P.TODAY()
    jetzt = monat_von(heute)
    monate = [monat_minus(jetzt, n) for n in range(1, SCHNITT_MONATE + 1)]
    mit_daten = {b["_ym"] for b in buchungen if b.get("_ym") in monate}
    if not mit_daten:
        return 0.0, 0
    summe = sum(b["_variabel"] for b in buchungen if b.get("_ym") in mit_daten
                and (personen_filter is None or personen_filter(b)))
    return summe / len(mit_daten), len(mit_daten)


def dashboard_zahlen(ctx, ansicht, meine_person):
    bs = ctx[0].get("buchungen", [])
    if not bs:
        return None
    filt = None if ansicht == "haushalt" else (lambda b: b["_personen"] == {meine_person})
    s, n = schnitt(bs, personen_filter=filt)
    aktuell = monat_summen([b for b in bs if filt is None or filt(b)], monat_von(P.TODAY()))
    offen = sum(1 for b in bs if (b.get("kategorie") or OFFEN) == OFFEN)
    return dict(schnitt=s, monate=n, aktuell=aktuell["variabel"], offen=offen)


def computed(entity, row, col, ctx):
    if entity == "buchungen":
        if col == "_betrag":
            return ("− " if row.get("art") != "Einnahme" else "+ ") + P.fmt_money(_f(row.get("betrag")))
        if col == "_herkunft":
            q = row.get("kat_quelle")
            if row.get("vertrag_id"):
                return "🔁 " + ctx[1].get("vertraege", {}).get(row["vertrag_id"], "Vertrag")
            return {"regel": "🪄 Regel", "hand": "✋ von Hand", "erkannt": "🔎 erkannt"}.get(
                q, "⬆ Import" if row.get("import_id") else "✋ von Hand")
    if entity == "hb_regeln" and col == "_treffer":
        return str(row.get("_treffer") or 0)
    if entity == "hb_budgets" and col == "_ist_monat":
        s = monat_summen(ctx[0].get("buchungen", []), monat_von(P.TODAY()))["kat"].get(row.get("kategorie"), 0.0)
        return P.fmt_money(s) or "0,00 €"
    return None


def row_class(entity, row):
    if entity == "buchungen":
        k = row.get("kategorie") or OFFEN
        if k == OFFEN:
            return "warn"
        return "muted" if k in (UMBUCHUNG, FEST) or row.get("vertrag_id") else ""
    if entity == "hb_regeln":
        return "muted" if row.get("aktiv") == "nein" else ""
    return None


def after_save(entity, rid, vals):
    if entity == "buchungen":  # von Hand gespeichert: Regeln ändern die Kategorie danach nicht mehr
        P.get_db().execute("UPDATE buchungen SET kat_quelle='hand' WHERE id=?", (rid,))
        P.get_db().commit()


def detail_extra(entity, row, ctx):
    if entity != "buchungen":
        return None
    regel_da = any(_norm(r.get("suchbegriff")) and _norm(r["suchbegriff"]) in _norm(row.get("empfaenger"))
                   for r in ctx[0].get("hb_regeln", []))
    return dict(regel_vorschlag=(row.get("empfaenger") or "").strip()[:60] if not regel_da else "",
                kategorie=row.get("kategorie") or OFFEN, offen=(row.get("kategorie") or OFFEN) == OFFEN)


def uebersicht(ctx, ym):
    data = ctx[0]
    bs = data.get("buchungen", [])
    akt, vor = monat_summen(bs, ym), monat_summen(bs, monat_minus(ym, 1))
    budgets = {}
    for b in data.get("hb_budgets", []):
        budgets[b.get("kategorie")] = budgets.get(b.get("kategorie"), 0.0) + _f(b.get("betrag"))
    zeilen = []
    for k in AUSGABE_KAT + [OFFEN]:
        ist, bud = akt["kat"].get(k, 0.0), budgets.get(k)
        if not ist and not bud and not vor["kat"].get(k):
            continue
        quote = round(ist / bud * 100) if bud else None
        zeilen.append(dict(kat=k, ist=ist, vor=vor["kat"].get(k, 0.0), budget=bud, quote=quote,
                           ampel="danger" if quote and quote > 100 else ("warn" if quote and quote >= BUDGET_WARN * 100
                                                                        else "")))
    zeilen.sort(key=lambda z: -z["ist"])
    verlauf = []
    for n in range(5, -1, -1):
        m = monat_minus(ym, n)
        verlauf.append(dict(ym=m, summe=monat_summen(bs, m)["variabel"]))
    hoechst = max((v["summe"] for v in verlauf), default=0) or 1
    for v in verlauf:
        v["prozent"] = round(v["summe"] / hoechst * 100)
    empf = {}
    for b in bs:
        if b.get("_ym") == ym and b["_variabel"] > 0:
            n = (b.get("empfaenger") or "ohne Empfänger").strip()
            empf[n] = empf.get(n, 0.0) + b["_variabel"]
    s, n = schnitt(bs)
    return dict(akt=akt, vor=vor, zeilen=zeilen, verlauf=verlauf, top=sorted(empf.items(), key=lambda x: -x[1])[:8],
                budget_summe=sum(budgets.values()), schnitt=s, schnitt_monate=n,
                ueber=[z for z in zeilen if z["ampel"] == "danger"])


def offene_gruppen(ctx, limit=60):
    """Unsortierte Umsätze nach Empfänger gruppiert – fürs schnelle Sortieren."""
    gruppen = {}
    for b in sorted(ctx[0].get("buchungen", []), key=lambda b: b.get("datum") or "", reverse=True):
        if (b.get("kategorie") or OFFEN) != OFFEN or P.row_level("buchungen", b) < 2:
            continue
        key = (_norm(b.get("empfaenger")) or _norm(b.get("zweck"))[:40], b.get("art"))
        g = gruppen.setdefault(key, dict(name=b.get("empfaenger") or b.get("zweck") or "ohne Empfänger",
                                         art=b.get("art"), ids=[], summe=0.0, beispiel=b))
        g["ids"].append(b["id"])
        g["summe"] += _f(b.get("betrag"))
    return sorted(gruppen.values(), key=lambda g: -len(g["ids"]))[:limit], len(gruppen)


MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]


def monat_name(ym, kurz=False):
    return (MONATE[ym[1] - 1][:3] if kurz else MONATE[ym[1] - 1]) + f" {ym[0]}"


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = portal.app
    from flask import abort, flash, redirect, render_template, request, url_for

    def zugriff(level=1):
        P.require_module(MODUL)
        if P.mod_level(MODUL) < level:
            abort(403)

    def ym_aus(s):
        m = re.fullmatch(r"(\d{4})-(\d{2})", s or "")
        if m and 1 <= int(m.group(2)) <= 12:
            return int(m.group(1)), int(m.group(2))
        return monat_von(P.TODAY())

    @app.route("/haushaltsbuch")
    @P.login_required()
    def haushaltsbuch_uebersicht():
        zugriff()
        ctx = P.filter_ctx(P.build_context())
        ym = ym_aus(request.args.get("monat"))
        u = uebersicht(ctx, ym)
        fmt = lambda m: f"{m[0]}-{m[1]:02d}"  # noqa: E731
        return render_template("haushaltsbuch.html", u=u, ym=ym, monat=monat_name(ym), fmt=fmt,
                               monat_name=monat_name, vor=fmt(monat_minus(ym, 1)), nach=fmt(monat_minus(ym, -1)),
                               ist_aktuell=ym >= monat_von(P.TODAY()), anzahl=len(ctx[0].get("buchungen", [])),
                               importe=sorted(ctx[0].get("hb_importe", []), key=lambda i: i.get("created") or "",
                                              reverse=True)[:5], names=ctx[1], heute=P.TODAY(), OFFEN=OFFEN)

    @app.route("/haushaltsbuch/import", methods=["GET", "POST"])
    @P.login_required("editor")
    def haushaltsbuch_import():
        zugriff(2)
        ctx = P.filter_ctx(P.build_context())
        konten = [k for k in ctx[0].get("konten", []) if k.get("status") != "aufgelöst"
                  and P.row_level("konten", k) >= 1]
        if request.method == "POST":
            datei = request.files.get("datei")
            kid = P.to_int(request.form.get("konto_id"), None)
            konto = next((k for k in konten if k["id"] == kid), None)
            if not datei or not datei.filename:
                flash("Bitte eine CSV-Datei auswählen.", "error")
            elif not konto:
                flash("Bitte das Konto bzw. die Karte auswählen, zu dem die Datei gehört.", "error")
            else:
                daten = datei.read(10 * 1024 * 1024 + 1)
                if len(daten) > 10 * 1024 * 1024:
                    flash("Die Datei ist größer als 10 MB – bitte einen kürzeren Zeitraum exportieren.", "error")
                else:
                    sicht = request.form.get("sichtbarkeit")
                    sicht = sicht if sicht in P.SICHTBARKEIT else (konto.get("sichtbarkeit") or "gemeinsam")
                    erg = importieren(text_aus_bytes(daten), kid, sicht, datei.filename)
                    if erg.get("fehler"):
                        flash(erg["fehler"], "error")
                    else:
                        P.audit("Umsätze importiert", "buchungen", None,
                                f"{erg['neu']} neu, {erg['doppelt']} schon vorhanden "
                                + (f"({ctx[1]['konten'][kid]})" if P.PRIVAT not in (sicht, konto.get("sichtbarkeit"))
                                   else f"({P.AUDIT_PRIVAT})"))
                        teile = [f"{erg['neu']} Umsätze übernommen"]
                        if erg["doppelt"]:
                            teile.append(f"{erg['doppelt']} waren schon da")
                        if erg["skip"]:
                            teile.append(f"{erg['skip']} übersprungen (vorgemerkt, andere Währung oder unlesbar)")
                        if erg["vertraege"]:
                            teile.append(f"{erg['vertraege']} Abbuchungen von Verträgen erkannt")
                        flash(" · ".join(teile) + ".", "ok")
                        if erg["offen"]:
                            return redirect(url_for("haushaltsbuch_sortieren"))
                        return redirect(url_for("haushaltsbuch_uebersicht"))
        importe = sorted(ctx[0].get("hb_importe", []), key=lambda i: i.get("created") or "", reverse=True)
        return render_template("haushaltsbuch_import.html", konten=konten, importe=importe, names=ctx[1],
                               SICHTBARKEIT=P.SICHTBARKEIT, vorwahl=P.to_int(request.args.get("konto_id"), None))

    @app.route("/haushaltsbuch/import/<int:iid>/loeschen", methods=["POST"])
    @P.login_required("editor")
    def haushaltsbuch_import_loeschen(iid):
        zugriff(2)
        db = P.get_db()
        imp = db.execute("SELECT * FROM hb_importe WHERE id=?", (iid,)).fetchone()
        if not imp or P.fremd_privat(dict(imp)):
            abort(404)
        n = 0
        for b in P.load_all("buchungen"):
            if b.get("import_id") == iid and P.row_level("buchungen", b) >= 2:
                P.delete_images("buchungen", b["id"])
                if b.get("sichtbarkeit") == P.PRIVAT:
                    P.audit_verbergen("buchungen", b["id"])
                db.execute("DELETE FROM belege WHERE entity='buchungen' AND entity_id=?", (b["id"],))
                db.execute("DELETE FROM buchungen WHERE id=?", (b["id"],))
                n += 1
        if not db.execute("SELECT 1 FROM buchungen WHERE import_id=?", (iid,)).fetchone():
            db.execute("DELETE FROM hb_importe WHERE id=?", (iid,))
        db.commit()
        P.audit("Import rückgängig gemacht", "buchungen", None, f"{n} Umsätze aus "
                + (P.AUDIT_PRIVAT if imp["sichtbarkeit"] == P.PRIVAT else imp["datei"]))
        flash(f"Import rückgängig gemacht: {n} Umsätze gelöscht.", "ok")
        return redirect(url_for("haushaltsbuch_import"))

    @app.route("/haushaltsbuch/sortieren", methods=["GET", "POST"])
    @P.login_required("editor")
    def haushaltsbuch_sortieren():
        zugriff(2)
        if request.method == "POST":
            db = P.get_db()
            erlaubt = {b["id"]: b for b in P.load_all("buchungen") if P.row_level("buchungen", b) >= 2}
            regeln_neu, sortiert = 0, 0
            vorhandene = {_norm(r.get("suchbegriff")) for r in P.load_all("hb_regeln")}
            now = dt.datetime.now().isoformat(timespec="seconds")
            for key in request.form:
                if not key.startswith("kat_"):
                    continue
                kat = request.form[key]
                if kat not in KATEGORIEN or kat == OFFEN:
                    continue
                gid = key[4:]
                ids = [P.to_int(x, None) for x in request.form.get(f"ids_{gid}", "").split(",")]
                ids = [i for i in ids if i in erlaubt]
                for i in ids:
                    db.execute("UPDATE buchungen SET kategorie=?, kat_quelle='hand', updated=? WHERE id=?",
                               (kat, now, i))
                    sortiert += 1
                such = (request.form.get(f"such_{gid}") or "").strip()
                if ids and request.form.get(f"regel_{gid}") and such and _norm(such) not in vorhandene:
                    art = erlaubt[ids[0]].get("art")
                    db.execute("INSERT INTO hb_regeln (suchbegriff, feld, kategorie, richtung, aktiv, "
                               "sichtbarkeit, owner_id, created, updated) VALUES (?, ?, ?, ?, 'ja', ?, ?, ?, ?)",
                               (such[:100], REGEL_FELDER[0], kat,
                                "nur Einnahmen" if art == "Einnahme" else "nur Ausgaben",
                                # nur aus privaten Umsätzen: Die Regel würde sonst den Händler verraten
                                P.PRIVAT if all(erlaubt[i].get("sichtbarkeit") == P.PRIVAT for i in ids)
                                else P.SICHTBARKEIT[0], P.current_uid(), now, now))
                    vorhandene.add(_norm(such))
                    regeln_neu += 1
            db.commit()
            weitere = regeln_anwenden() if regeln_neu else 0
            P.audit("Umsätze sortiert", "buchungen", None, f"{sortiert} Umsätze, {regeln_neu} neue Regeln")
            flash(f"{sortiert} Umsätze sortiert" + (f", {regeln_neu} Regeln angelegt" if regeln_neu else "")
                  + (f" – damit gleich {weitere} weitere sortiert" if weitere else "") + ".", "ok")
            return redirect(url_for("haushaltsbuch_sortieren"))
        ctx = P.filter_ctx(P.build_context())
        gruppen, gesamt = offene_gruppen(ctx)
        return render_template("haushaltsbuch_sortieren.html", gruppen=gruppen, gesamt=gesamt,
                               ausgabe_kat=AUSGABE_KAT + [FEST, UMBUCHUNG], einnahme_kat=EINNAHME_KAT + [UMBUCHUNG],
                               names=ctx[1])

    @app.route("/haushaltsbuch/regeln-anwenden", methods=["POST"])
    @P.login_required("editor")
    def haushaltsbuch_regeln_anwenden():
        zugriff(2)
        alle = request.form.get("alle") == "1"
        n = regeln_anwenden(nur_offen=not alle)
        P.audit("Regeln angewendet", "buchungen", None, f"{n} Umsätze geändert")
        flash(f"Regeln angewendet: {n} Umsätze neu sortiert. Von Hand sortierte bleiben unverändert.", "ok")
        nxt = request.form.get("next", "")
        return redirect(P.intern(nxt) or url_for("haushaltsbuch_uebersicht"))
