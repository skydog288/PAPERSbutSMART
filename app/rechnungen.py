"""
Modul Rechnungen: Kaufbelege für die Garantie und steuerlich wichtige Rechnungen.

- Garantie verfolgen: Gewährleistung/Garantie bis (aus Kaufdatum + Monate), Rückgabefrist, Seriennummer,
  Status „Garantiefall“. Erinnerung vor Ablauf in Übersicht, Kalender-Abo und Mails.
- Steuer: Werbungskosten (mit beruflichem Anteil), Krankheitskosten, haushaltsnahe Dienstleistungen und
  Handwerkerleistungen (§ 35a, nur Arbeitskosten), Spenden, Vorsorge. Jahresübersicht je Person mit
  Pauschbetrag, Steuerermäßigung nach § 35a und CSV für den Steuerberater.
- Belege aus Paperless und Fotos (z. B. Kassenbon) am Eintrag.

Einbindung in app.py wie beim Modul KFZ: entities(), anreichern(), fristen(), computed(), row_class(),
detail_extra(), register().
"""
import csv
import datetime as dt
import io

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MODUL = "rechnungen"
KATEGORIEN = ["Elektronik & Computer", "Haushaltsgeräte", "Möbel & Einrichtung", "Werkzeug & Garten",
              "Kleidung & Schuhe", "Handwerker & Dienstleistung", "Gesundheit", "Arbeit & Beruf", "Auto & Fahrrad",
              "Haus & Wohnung", "Freizeit & Sport", "Sonstiges"]
STATUS = ["aktiv", "Garantiefall läuft", "erledigt / Gerät weg"]
ZAHLUNGSARTEN = ["Überweisung", "Lastschrift", "Karte", "PayPal / online", "bar"]

KEINE = "nicht steuerrelevant"
WERBUNG = "Werbungskosten (Beruf)"
KRANK = "Krankheitskosten"
HAUSHALT = "Haushaltsnahe Dienstleistung (§ 35a)"
HANDWERK = "Handwerkerleistung (§ 35a)"
SPENDE = "Spende / Mitgliedsbeitrag"
VORSORGE = "Vorsorge / Versicherung"
SONST = "Sonstiges für die Steuer"
STEUERARTEN = [KEINE, WERBUNG, KRANK, HAUSHALT, HANDWERK, SPENDE, VORSORGE, SONST]

# Steuerwerte (Stand 2026) – bei Gesetzesänderungen hier anpassen
ARBEITNEHMER_PAUSCHBETRAG = 1230.0   # Werbungskosten, je berufstätige Person
SATZ_35A = 0.20                      # 20 % der Arbeitskosten werden von der Steuer abgezogen
MAX_HAUSHALT = 4000.0                # höchstens 4.000 € Ermäßigung (haushaltsnahe Dienstleistungen)
MAX_HANDWERK = 1200.0                # höchstens 1.200 € Ermäßigung (Handwerker, also 6.000 € Arbeitskosten)
ARBEITSMITTEL_GRENZE = 952.0         # bis 800 € netto (952 € brutto) sofort absetzbar, darüber verteilt
STAND = "Stand 2026"
OHNE_GEWAEHR = ("Berechnung ohne Gewähr – keine Steuerberatung. Beträge und Grenzen bitte mit Steuerberater, "
                "Lohnsteuerhilfe oder Steuer-Software prüfen.")

ENTITY_NAMEN = ("rechnungen",)
BELEG_ENTITIES = ("rechnungen",)
BILD_ENTITIES = ("rechnungen",)
DETAIL_KEY = "rechnung"  # Name, unter dem detail_extra() in der Detailseite ankommt
COMPUTED_LABELS = {"_garantie": "Garantie bis", "_absetzbar": "Für die Steuer"}
PAPERLESS_SUCHE = {"rechnungen": ("rechnungsnummer", "haendler", "bezeichnung")}


def entities(F, SICHTBARKEIT, PRIVAT_HILFE):
    return {
        "rechnungen": dict(
            title="Rechnungen", singular="Rechnung", icon="🧾", module=MODUL,
            display=["bezeichnung", "haendler"], display_sep=" · ", default_sort="datum", default_desc=True,
            fields=[
                F("bezeichnung", "Was wurde gekauft bzw. gemacht?", required=True, section="Rechnung",
                  placeholder="z. B. Waschmaschine, Brille, Laptop fürs Büro, Heizungswartung"),
                F("datum", "Rechnungs- bzw. Kaufdatum", "date", required=True),
                F("haendler", "Händler / Aussteller", suggest=True, placeholder="z. B. Elektromarkt, Optiker"),
                F("betrag", "Betrag brutto (€)", "money", required=True),
                F("kategorie", "Kategorie", "select", options=KATEGORIEN, default="Elektronik & Computer"),
                F("person_id", "Für wen?", "ref", ref="personen",
                  help="Wichtig für die Steuer: Werbungskosten zählen bei der Person, die den Beruf ausübt"),
                F("rechnungsnummer", "Rechnungsnummer"),
                F("konto_id", "Bezahlt von", "ref", ref="konten", module="konten"),
                F("zahlungsart", "Bezahlt per", "select", options=ZAHLUNGSARTEN, default="Überweisung",
                  help="Für § 35a (Handwerker, Haushaltshilfe) erkennt das Finanzamt nur Überweisungen an, keine "
                       "Barzahlung"),
                F("bezahlt_am", "Bezahlt am", "date", help="Für die Steuer zählt das Jahr der Zahlung. Leer = wie "
                                                           "Rechnungsdatum."),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
                  help=PRIVAT_HILFE + " Tipp: Arztrechnungen z. B. auf „nur für mich“ stellen."),
                F("status", "Status", "select", options=STATUS, default="aktiv",
                  help="„erledigt / Gerät weg“ beendet die Garantie-Erinnerung"),
                F("garantie_monate", "Garantie / Gewährleistung (Monate)", "int", section="Garantie & Rückgabe",
                  placeholder="z. B. 24",
                  help="Gesetzliche Gewährleistung beim Händler: 24 Monate. Herstellergarantien sind oft länger. "
                       "Leer = keine Garantie verfolgen."),
                F("garantie_bis", "Garantie bis", "date", help="Leer = Kaufdatum + Monate"),
                F("rueckgabe_bis", "Rückgabe / Widerruf bis", "date",
                  help="Online-Käufe: meist 14 Tage Widerrufsrecht ab Erhalt der Ware"),
                F("hersteller", "Hersteller / Modell", suggest=True),
                F("seriennummer", "Seriennummer"),
                F("fahrzeug_id", "Gehört zu Fahrzeug", "ref", ref="fahrzeuge", module="kfz"),
                F("immobilie_id", "Gehört zu Immobilie", "ref", ref="immobilien", module="immobilien"),
                F("steuerart", "Für die Steuer", "select", options=STEUERARTEN, default=KEINE, section="Steuer"),
                F("steuerjahr", "Steuerjahr", "int", help="Leer = Jahr der Zahlung"),
                F("beruf_anteil", "Beruflicher Anteil (%)", "int", default="100",
                  help="Nur für Werbungskosten, z. B. 50 bei einem Laptop, der auch privat genutzt wird"),
                F("arbeitskosten", "Davon Arbeits-, Maschinen- und Fahrtkosten (€)", "money",
                  help="Nur für § 35a: Material zählt nicht. Steht meist getrennt auf der Rechnung (inkl. MwSt.)."),
                F("erstattet", "Erstattet bekommen (€)", "money",
                  help="z. B. von Krankenkasse, Zusatzversicherung, Beihilfe oder Arbeitgeber – zählt nicht mit"),
                F("notiz", "Notiz", "textarea", section="Sonstiges"),
            ],
            list_cols=["datum", "bezeichnung", "haendler", "betrag", "kategorie", "_garantie", "steuerart",
                       "_belege", "_bilder"],
        ),
    }


def _f(v):
    return P.to_float(v) or 0.0


def zahl_datum(r):
    return P.parse_date(r.get("bezahlt_am")) or P.parse_date(r.get("datum"))


def garantie_ende(r):
    d = P.parse_date(r.get("garantie_bis"))
    if d:
        return d
    monate, kauf = P.to_int(r.get("garantie_monate"), 0), P.parse_date(r.get("datum"))
    return P.add_months(kauf, monate) if monate and kauf else None


def absetzbar(r):
    """Betrag, der für die Steuer zählt (vor Pauschbetrag, zumutbarer Belastung bzw. 20 %-Rechnung)."""
    art = r.get("steuerart") or KEINE
    netto = max(_f(r.get("betrag")) - _f(r.get("erstattet")), 0.0)
    if art == WERBUNG:
        anteil = P.to_int(r.get("beruf_anteil"), 100)
        anteil = 100 if anteil is None else max(0, min(anteil, 100))
        return netto * anteil / 100
    if art in (HAUSHALT, HANDWERK):
        return _f(r.get("arbeitskosten"))
    if art == KEINE:
        return 0.0
    return netto


def anreichern(ctx):
    data = ctx[0]
    for r in data.get("rechnungen", []):
        r["_garantie_bis"] = garantie_ende(r)
        d = zahl_datum(r)
        r["_jahr"] = P.to_int(r.get("steuerjahr"), 0) or (d.year if d else None)
        r["_absetzbar"] = absetzbar(r)
        r["_garantie_aktiv"] = bool(r["_garantie_bis"]) and r.get("status") != STATUS[2]


def fristen(ctx, add):
    data, names, _ = ctx
    heute = P.TODAY()
    for r in data.get("rechnungen", []):
        if r.get("status") == STATUS[2]:
            continue
        basis = dict(modul=MODUL, bezug=names.get("rechnungen", {}).get(r["id"], ""), bezug_entity="rechnungen",
                     bezug_id=r["id"], link_entity="rechnungen", link_id=r["id"])
        d = r.get("_garantie_bis")
        if d and d >= heute - dt.timedelta(days=30):
            add(datum=d, titel="Garantie endet", art="Garantie",
                hinweis="Gerät vorher prüfen – Mängel jetzt melden", **basis)
        d = P.parse_date(r.get("rueckgabe_bis"))
        if d and d >= heute - dt.timedelta(days=3):
            add(datum=d, titel="Rückgabefrist endet", art="Garantie", **basis)


def computed(entity, row, col, ctx):
    if entity != "rechnungen":
        return None
    if col == "_garantie":
        d = row.get("_garantie_bis")
        if not d:
            return ""
        return P.fmt_date(d) + (" (abgelaufen)" if d < P.TODAY() else "")
    if col == "_absetzbar":
        return P.fmt_money(row.get("_absetzbar")) if row.get("_absetzbar") else ""
    return None


def row_class(entity, row):
    if entity != "rechnungen":
        return None
    if row.get("status") == STATUS[2]:
        return "muted"
    if row.get("status") == STATUS[1]:
        return "warn"
    d = row.get("_garantie_bis")
    if d and 0 <= (d - P.TODAY()).days <= P.WARN_DAYS:
        return "warn"
    return ""


def detail_extra(entity, row, ctx):
    if entity != "rechnungen":
        return None
    heute = P.TODAY()
    d = row.get("_garantie_bis")
    art = row.get("steuerart") or KEINE
    hinweise = []
    if art in (HAUSHALT, HANDWERK):
        if not P.to_float(row.get("arbeitskosten")):
            hinweise.append("Für § 35a zählen nur die Arbeits-, Maschinen- und Fahrtkosten – bitte den Anteil "
                            "eintragen (steht meist getrennt auf der Rechnung).")
        if row.get("zahlungsart") == "bar":
            hinweise.append("Barzahlungen erkennt das Finanzamt bei § 35a nicht an – nur Überweisungen.")
    if art == WERBUNG and _f(row.get("betrag")) > ARBEITSMITTEL_GRENZE:
        hinweise.append("Arbeitsmittel über 800 € netto (952 € brutto) werden meist über mehrere Jahre abgeschrieben "
                        "– Computer und Software ausgenommen, die dürfen sofort abgesetzt werden.")
    if art != KEINE and not row.get("_belege_n") and not row.get("_bilder_n"):
        hinweise.append("Noch kein Beleg verknüpft – für die Steuer die Rechnung aus Paperless verknüpfen oder ein "
                        "Foto hochladen.")
    return dict(garantie_bis=d, garantie_tage=(d - heute).days if d else None, steuer=art != KEINE,
                art=art, jahr=row.get("_jahr"), absetzbar=row.get("_absetzbar"), hinweise=hinweise)


# ---------------------------------------------------------------------------- Steuer-Jahresübersicht
def steuer_jahr(ctx, jahr):
    data, names, _ = ctx
    posten = [r for r in data.get("rechnungen", []) if r.get("_jahr") == jahr and (r.get("steuerart") or KEINE) != KEINE]
    gruppen = {a: [] for a in STEUERARTEN[1:]}
    for r in sorted(posten, key=lambda r: (zahl_datum(r) or dt.date.min)):
        gruppen.setdefault(r.get("steuerart"), []).append(r)
    summe = {a: sum(r["_absetzbar"] for r in rs) for a, rs in gruppen.items()}
    # Werbungskosten je Person mit Vergleich zum Arbeitnehmer-Pauschbetrag
    wk = {}
    for r in gruppen[WERBUNG]:
        n = names.get("personen", {}).get(r.get("person_id"), "ohne Person")
        wk[n] = wk.get(n, 0.0) + r["_absetzbar"]
    wk_personen = [dict(name=n, summe=s, ueber=s > ARBEITNEHMER_PAUSCHBETRAG,
                        fehlt=max(ARBEITNEHMER_PAUSCHBETRAG - s, 0.0)) for n, s in sorted(wk.items())]
    # § 35a: dazu Beträge aus Immobilien (Neben- und Hauskosten des selbst bewohnten Zuhauses)
    immo_35a = 0.0
    if "immobilien" in data and P.immobilien:
        for o in data["immobilien"]:
            if o.get("rolle") != P.immobilien.VERMIETET:
                immo_35a += P.immobilien.jahresuebersicht(ctx, o, jahr).get("haushaltsnah") or 0.0
    haushalt_basis = summe[HAUSHALT] + immo_35a
    erm_haushalt = min(haushalt_basis * SATZ_35A, MAX_HAUSHALT)
    erm_handwerk = min(summe[HANDWERK] * SATZ_35A, MAX_HANDWERK)
    ohne_beleg = [r for r in posten if not r.get("_belege_n") and not r.get("_bilder_n")]
    bar = [r for r in gruppen[HAUSHALT] + gruppen[HANDWERK] if r.get("zahlungsart") == "bar"]
    ohne_arbeit = [r for r in gruppen[HAUSHALT] + gruppen[HANDWERK] if not P.to_float(r.get("arbeitskosten"))]
    jahre = sorted({r["_jahr"] for r in data.get("rechnungen", []) if r.get("_jahr")} | {P.TODAY().year}, reverse=True)
    return dict(jahr=jahr, gruppen=gruppen, summe=summe, wk_personen=wk_personen, immo_35a=immo_35a,
                haushalt_basis=haushalt_basis, erm_haushalt=erm_haushalt, erm_handwerk=erm_handwerk,
                erm_35a=erm_haushalt + erm_handwerk, ohne_beleg=ohne_beleg, bar=bar, ohne_arbeit=ohne_arbeit,
                anzahl=len(posten), jahre=jahre)


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = portal.app
    from flask import Response, abort, render_template, request

    def zugriff():
        P.require_module(MODUL)
        if P.mod_level(MODUL) < 1:
            abort(403)

    @app.route("/rechnungen")
    @P.login_required()
    def rechnungen_uebersicht():
        zugriff()
        ctx = P.filter_ctx(P.build_context())
        data, names, _ = ctx
        heute = P.TODAY()
        alle = data.get("rechnungen", [])
        garantien = sorted((r for r in alle if r["_garantie_aktiv"] and r["_garantie_bis"] >= heute),
                           key=lambda r: r["_garantie_bis"])
        faelle = [r for r in alle if r.get("status") == STATUS[1]]
        rueckgabe = sorted((r for r in alle if P.parse_date(r.get("rueckgabe_bis"))
                            and P.parse_date(r.get("rueckgabe_bis")) >= heute and r.get("status") != STATUS[2]),
                           key=lambda r: r.get("rueckgabe_bis"))
        st = steuer_jahr(ctx, heute.year)
        return render_template("rechnungen.html", garantien=garantien, faelle=faelle, rueckgabe=rueckgabe,
                               st=st, names=names, heute=heute, anzahl=len(alle), today_iso=heute.isoformat(),
                               bald=sum(1 for r in garantien if (r["_garantie_bis"] - heute).days <= P.WARN_DAYS),
                               KEINE=KEINE, WERBUNG=WERBUNG, KRANK=KRANK, HANDWERK=HANDWERK)

    @app.route("/rechnungen/steuer")
    @app.route("/rechnungen/steuer/<int:jahr>")
    @P.login_required()
    def rechnungen_steuer(jahr=None):
        zugriff()
        ctx = P.filter_ctx(P.build_context())
        jahr = jahr or P.to_int(request.args.get("jahr"), 0) or P.TODAY().year
        st = steuer_jahr(ctx, jahr)
        if request.args.get("format") == "csv":
            out = io.StringIO()
            out.write("﻿")
            w = csv.writer(out, delimiter=";")
            w.writerow([f"Steuerrelevante Rechnungen {jahr}"])
            w.writerow(["Art", "Datum", "Bezahlt am", "Was", "Händler", "Person", "Betrag", "Erstattet",
                        "Beruflicher Anteil %", "Arbeitskosten (§ 35a)", "Zählt für die Steuer", "Beleg vorhanden"])
            for art, rs in st["gruppen"].items():
                for r in rs:
                    w.writerow([art, P.fmt_date(r.get("datum")), P.fmt_date(r.get("bezahlt_am")),
                                P.csv_text(r.get("bezeichnung") or ""), P.csv_text(r.get("haendler") or ""),
                                P.csv_text(ctx[1].get("personen", {}).get(r.get("person_id"), "")),
                                P.fmt_money(_f(r.get("betrag"))), P.fmt_money(_f(r.get("erstattet"))),
                                r.get("beruf_anteil") or "", P.fmt_money(_f(r.get("arbeitskosten"))),
                                P.fmt_money(r["_absetzbar"]),
                                "ja" if r.get("_belege_n") or r.get("_bilder_n") else "nein"])
            w.writerow([])
            for art in STEUERARTEN[1:]:
                w.writerow(["Summe", art, P.fmt_money(st["summe"][art])])
            if st["immo_35a"]:
                w.writerow(["dazu § 35a aus Immobilien (Neben-/Hauskosten)", "", P.fmt_money(st["immo_35a"])])
            w.writerow([f"Mögliche Steuerermäßigung § 35a ({STAND})", "", P.fmt_money(st["erm_35a"])])
            w.writerow([OHNE_GEWAEHR])
            P.audit("Steuerübersicht Rechnungen exportiert", "rechnungen", None, str(jahr))
            return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f"attachment; filename=rechnungen_steuer_{jahr}.csv"})
        return render_template("rechnungen_steuer.html", st=st, jahr=jahr, names=ctx[1], heute=P.TODAY(),
                               arten=STEUERARTEN[1:], WERBUNG=WERBUNG, KRANK=KRANK, HAUSHALT=HAUSHALT,
                               HANDWERK=HANDWERK, pausch=ARBEITNEHMER_PAUSCHBETRAG, max_haushalt=MAX_HAUSHALT,
                               max_handwerk=MAX_HANDWERK, stand=STAND, ohne_gewaehr=OHNE_GEWAEHR)
