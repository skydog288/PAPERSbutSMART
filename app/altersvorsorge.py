"""
Modul Altersvorsorge: was jede Person fürs Alter hat und wie viel davon im Monat ankommt.

- Vorsorge-Bausteine je Person: gesetzliche Rente, Zusatzversorgung im öffentlichen Dienst, Beamtenversorgung,
  Betriebsrente, Riester, Rürup, private Rentenversicherung, Lebensversicherung, Depot, Sparpläne.
- Stand laut Renteninformation bzw. Standmitteilung: bisher erreichte Rente, Rente laut Hochrechnung,
  Guthaben heute, Kapital bei Auszahlung. Ein Beitrag läuft entweder über einen verknüpften Vertrag
  (zählt dann schon dort) oder wird hier direkt eingetragen (z. B. ETF-Sparplan).
- Regelaltersgrenze aus dem Geburtsdatum, voraussichtlicher Rentenbeginn.
- Übersicht je Person: erwartetes Einkommen im Alter (grob netto) gegen den Bedarf (Anteil vom heutigen
  Netto) → Rentenlücke. Grobe Orientierung, keine Beratung.
- Fristen: Rente beantragen (3 Monate vor Beginn), Auszahlung eines Vertrags, Wiedervorlage.
  Hinweis, wenn eine Standmitteilung älter als 15 Monate ist.

Einbindung in app.py: Eintrag in ERWEITERUNGEN (siehe CLAUDE.md).
"""
import datetime as dt

P = None  # Portal-Modul (app.py), wird in register() gesetzt

MODUL = "altersvorsorge"

GESETZLICH = "Gesetzliche Rente"
ZUSATZ_OED = "Zusatzversorgung öffentlicher Dienst"
BEAMTE = "Beamtenversorgung / Pension"
BAV = "Betriebsrente (bAV)"
RIESTER = "Riester-Rente"
RUERUP = "Rürup- / Basisrente"
PRIVAT_RV = "Private Rentenversicherung"
LEBEN = "Kapitallebensversicherung"
DEPOT = "Depot / ETF-Sparplan"
SPAREN = "Sparplan / Bausparen / Tagesgeld"
SONST = "Sonstiges"
ARTEN = [GESETZLICH, ZUSATZ_OED, BEAMTE, BAV, RIESTER, RUERUP, PRIVAT_RV, LEBEN, DEPOT, SPAREN, SONST]
# Bausteine, die als monatliche Rente gezahlt werden (Rest: Kapital, das man sich selbst einteilt)
RENTEN_ARTEN = (GESETZLICH, ZUSATZ_OED, BEAMTE, BAV, RIESTER, RUERUP, PRIVAT_RV)
STATUS = ["läuft (Beiträge)", "beitragsfrei", "in Auszahlung", "beendet / ausgezahlt"]
LAEUFT, BEITRAGSFREI, AUSZAHLUNG, BEENDET = STATUS

# Annahmen für die grobe Rechnung – bewusst einfach gehalten
ABZUG_RENTE = 0.20     # von der Brutto-Rente gehen grob 20 % für Kranken-/Pflegeversicherung und Steuer ab
BEDARF_QUOTE = 0.80    # im Alter braucht man erfahrungsgemäß etwa 80 % des heutigen Nettos
ENTNAHME_JAHRE = 25    # Kapital (Depot, Sparplan, Lebensversicherung) wird auf so viele Jahre verteilt
STAND_ALT_MONATE = 15  # Renteninformation kommt jährlich – älter heißt: neue Werte eintragen
ANTRAG_MONATE = 3      # Rente etwa 3 Monate vor Beginn beantragen
OHNE_GEWAEHR = ("Grobe Schätzung ohne Gewähr – keine Renten- oder Finanzberatung. Für eine genaue Auskunft: "
                "Renteninformation, Standmitteilungen der Anbieter und die kostenlose Beratung der Deutschen "
                "Rentenversicherung.")

ENTITY_NAMEN = ("vorsorge",)
BELEG_ENTITIES = ("vorsorge",)
COMPUTED_LABELS = {"_rente_monat": "Rente / Monat (erwartet)", "_stand": "Stand vom", "_beitrag_monat": "Beitrag / Monat"}
PAPERLESS_SUCHE = {"vorsorge": ("vertragsnummer", "anbieter", "bezeichnung")}


def entities(F, SICHTBARKEIT, PRIVAT_HILFE):
    return {
        "vorsorge": dict(
            title="Vorsorge-Bausteine", singular="Vorsorge-Baustein", icon="🌅", module=MODUL,
            display=["bezeichnung", "anbieter"], display_sep=" · ", default_sort="bezeichnung",
            fields=[
                F("bezeichnung", "Bezeichnung", required=True, section="Baustein",
                  placeholder="z. B. Gesetzliche Rente Max, Betriebsrente, ETF-Sparplan"),
                F("art", "Art", "select", options=ARTEN, default=GESETZLICH),
                F("person_id", "Für wen?", "ref", ref="personen", required=True),
                F("anbieter", "Anbieter / Träger", suggest=True,
                  placeholder="z. B. Deutsche Rentenversicherung, Versorgungskasse, Versicherung, Bank"),
                F("vertragsnummer", "Vertrags- / Versicherungsnummer",
                  help="Bei der gesetzlichen Rente: Versicherungsnummer aus der Renteninformation"),
                F("vertrag_id", "Gehört zu Vertrag", "ref", ref="vertraege", module="vertraege",
                  help="Läuft der Beitrag schon als Vertrag (Kategorie „Sparen & Altersvorsorge“)? Dann hier "
                       "verknüpfen – der Beitrag wird dort gezählt und nicht doppelt."),
                F("konto_id", "Depot / Konto", "ref", ref="konten", module="konten",
                  help="Bei Depot oder Sparplan: wo das Geld liegt"),
                F("sichtbarkeit", "Sichtbar für", "select", options=SICHTBARKEIT, default="gemeinsam",
                  help=PRIVAT_HILFE),
                F("status", "Status", "select", options=STATUS, default=LAEUFT),
                F("stand_datum", "Stand vom", "date", section="Stand laut Unterlagen",
                  help="Datum der letzten Renteninformation bzw. Standmitteilung. Kommt meist einmal im Jahr."),
                F("rente_bisher", "Bisher erreichte Rente (€ / Monat)", "money",
                  help="Was es heute schon gäbe, wenn keine Beiträge mehr dazukommen"),
                F("rente_prognose", "Rente laut Hochrechnung (€ / Monat)", "money",
                  help="Brutto-Rente bei Rentenbeginn, wenn es so weiterläuft wie bisher. In der Renteninformation: "
                       "„Höhe Ihrer künftigen Regelaltersrente“ (ohne Rentenanpassung)."),
                F("wert_aktuell", "Guthaben / Wert heute (€)", "money",
                  help="Depotwert, Guthaben oder Rückkaufswert laut Standmitteilung"),
                F("kapital_prognose", "Kapital bei Auszahlung (€)", "money",
                  help="Laut Standmitteilung, falls angegeben. Sonst rechnet das Portal mit Guthaben, Beitrag und "
                       "Rendite."),
                F("rendite", "Angenommene Rendite (% pro Jahr)", "number",
                  help="Nur für Depot und Sparpläne ohne Hochrechnung, z. B. 4. Leer = 0 %."),
                F("auszahlung_ab", "Auszahlung ab", "date",
                  help="Leer = Rentenbeginn der Person (Regelaltersgrenze)"),
                F("beitrag", "Eigener Beitrag (€)", "money", section="Beitrag",
                  help="Nur ausfüllen, wenn kein Vertrag verknüpft ist (z. B. ETF-Sparplan) – zählt dann als "
                       "Ausgabe in der Übersicht"),
                F("zahlweise", "Zahlweise", "select", options=["monatlich", "vierteljährlich", "halbjährlich",
                                                              "jährlich"], default="monatlich"),
                F("arbeitgeber_anteil", "Davon zahlt der Arbeitgeber (€ / Monat)", "money",
                  help="Bei Betriebsrente oder Zusatzversorgung – zur Information"),
                F("zulagen", "Zulagen / Förderung (€ / Jahr)", "money",
                  help="z. B. Riester-Zulagen – zur Information"),
                F("todesfall", "Im Todesfall", "textarea", rows=3, section="Notfall & Sonstiges",
                  placeholder="z. B. Hinterbliebenenrente beantragen, Guthaben geht an Bezugsberechtigte",
                  help="Erscheint im Notfallordner"),
                F("bezugsberechtigt", "Bezugsberechtigt", placeholder="z. B. Ehepartner/in"),
                F("kundenportal", "Kundenportal", "url", placeholder="https://…"),
                F("bitwarden", "Bitwarden-Eintrag", "url", placeholder="https://vault.bitwarden.com/#/vault?itemId=…"),
                F("wiedervorlage", "Wieder prüfen am", "date", help="Erscheint als Frist"),
                F("notiz", "Notiz", "textarea"),
            ],
            list_cols=["bezeichnung", "art", "person_id", "anbieter", "_rente_monat", "_beitrag_monat", "_stand",
                       "status", "_belege"],
        ),
    }


def _f(v):
    return P.to_float(v) or 0.0


# ---------------------------------------------------------------------------- Rechnungen
def regelaltersgrenze(geburtstag):
    """(Jahre, Monate) der Regelaltersgrenze nach Geburtsjahr (§ 235 SGB VI)."""
    y = geburtstag.year
    if y <= 1946:
        return 65, 0
    if y <= 1958:
        return 65, y - 1946      # 1947: 65 + 1 Monat … 1958: 66
    if y <= 1963:
        return 66, 2 * (y - 1958)  # 1959: 66 + 2 Monate … 1963: 66 + 10 Monate
    return 67, 0


def rentenbeginn(geburtstag):
    """Erster Tag des Monats nach Erreichen der Regelaltersgrenze. Wer am 1. Geburtstag hat, erreicht sie
    rechtlich schon am Vortag – dann beginnt die Rente einen Monat früher."""
    jahre, monate = regelaltersgrenze(geburtstag)
    erreicht = P.add_months(geburtstag, jahre * 12 + monate) - dt.timedelta(days=1)
    return P.add_months(dt.date(erreicht.year, erreicht.month, 1), 1)


def beitrag_monat(r):
    """Eigener Beitrag pro Monat – nur, wenn kein Vertrag verknüpft ist und Beiträge laufen."""
    if r.get("vertrag_id") or r.get("status") != LAEUFT:
        return 0.0
    teiler = {"monatlich": 1, "vierteljährlich": 3, "halbjährlich": 6, "jährlich": 12}.get(r.get("zahlweise"), 1)
    return _f(r.get("beitrag")) / teiler


def kapital_bei_auszahlung(r, beginn, monatsbeitrag, heute):
    """Kapital laut Standmitteilung oder hochgerechnet aus Guthaben, Beitrag und Rendite."""
    if _f(r.get("kapital_prognose")):
        return _f(r.get("kapital_prognose"))
    wert = _f(r.get("wert_aktuell"))
    if not beginn or beginn <= heute:
        return wert
    monate = (beginn.year - heute.year) * 12 + beginn.month - heute.month
    zins = (P.to_float(r.get("rendite")) or 0.0) / 100 / 12
    if zins:
        wachstum = (1 + zins) ** monate
        return wert * wachstum + monatsbeitrag * (wachstum - 1) / zins
    return wert + monatsbeitrag * monate


def anreichern(ctx):
    data, _names, by_id = ctx
    heute = P.TODAY()
    personen = by_id.get("personen", {})
    vertraege = by_id.get("vertraege", {})
    for p in personen.values():  # auch ohne Recht für „Haushalt“: der Rentenbeginn gehört zur Vorsorge
        geb = P.parse_date(p.get("geburtsdatum"))
        p["_rentenbeginn"] = rentenbeginn(geb) if geb else None
    for r in data.get("vorsorge", []):
        person = personen.get(r.get("person_id")) or {}
        beginn = P.parse_date(r.get("auszahlung_ab")) or person.get("_rentenbeginn")
        r["_beginn"] = beginn
        v = vertraege.get(r.get("vertrag_id"))
        r["_beitrag"] = (v["_monat"] if v and v.get("status") in ("aktiv", "gekündigt") and r.get("status") == LAEUFT
                         else beitrag_monat(r))
        r["_eigener_beitrag"] = beitrag_monat(r)
        r["_ist_rente"] = r.get("art") in RENTEN_ARTEN and bool(_f(r.get("rente_prognose")) or _f(r.get("rente_bisher")))
        if r.get("status") == BEENDET:
            r["_rente"], r["_kapital"], r["_netto"] = 0.0, 0.0, 0.0
        elif r["_ist_rente"]:
            brutto = _f(r.get("rente_prognose")) if r.get("status") == LAEUFT else 0.0
            brutto = brutto or _f(r.get("rente_bisher")) or _f(r.get("rente_prognose"))
            r["_rente"], r["_kapital"] = brutto, 0.0
            r["_netto"] = brutto * (1 - ABZUG_RENTE)
        else:
            mb = r["_beitrag"] if r.get("status") == LAEUFT else 0.0
            r["_kapital"] = kapital_bei_auszahlung(r, beginn, mb, heute)
            r["_rente"] = r["_kapital"] / (ENTNAHME_JAHRE * 12) if r["_kapital"] else 0.0
            r["_netto"] = r["_rente"]
        d = P.parse_date(r.get("stand_datum"))
        r["_stand_alt"] = bool(d) and P.add_months(d, STAND_ALT_MONATE) < heute and r.get("status") != BEENDET


def fristen(ctx, add):
    data, names, by_id = ctx
    heute = P.TODAY()
    gesehen = set()
    for r in data.get("vorsorge", []):
        if r.get("status") in (BEENDET, AUSZAHLUNG):
            continue
        basis = dict(modul=MODUL, bezug=names.get("vorsorge", {}).get(r["id"], ""), bezug_entity="vorsorge",
                     bezug_id=r["id"], link_entity="vorsorge", link_id=r["id"])
        b = r.get("_beginn")
        if b and b >= heute - dt.timedelta(days=30):
            wer = names.get("personen", {}).get(r.get("person_id"), "")
            if r.get("art") == GESETZLICH:
                if r.get("person_id") not in gesehen:  # pro Person nur einmal
                    gesehen.add(r.get("person_id"))
                    add(datum=P.add_months(b, -ANTRAG_MONATE), titel="Rente beantragen" + (f" ({wer})" if wer else ""),
                        art="Altersvorsorge", hinweis=f"Rentenbeginn {P.fmt_date(b)}", **basis)
            else:
                add(datum=P.add_months(b, -ANTRAG_MONATE), titel="Auszahlung vorbereiten" + (f" ({wer})" if wer else ""),
                    art="Altersvorsorge", hinweis=f"Auszahlung ab {P.fmt_date(b)} – Anbieter kontaktieren, "
                                                  "Rente oder Kapital wählen", **basis)
        d = P.parse_date(r.get("wiedervorlage"))
        if d and d >= heute - dt.timedelta(days=30):
            add(datum=d, titel="Vorsorge prüfen", art="Altersvorsorge", **basis)


def computed(entity, row, col, ctx):
    if entity != "vorsorge":
        return None
    if col == "_rente_monat":
        if row.get("status") == BEENDET or not row.get("_rente"):
            return ""
        txt = P.fmt_money(row["_rente"])
        return txt + (" brutto" if row.get("_ist_rente") else " (aus Kapital)")
    if col == "_beitrag_monat":
        return P.fmt_money(row["_beitrag"]) if row.get("_beitrag") else ""
    if col == "_stand":
        d = P.parse_date(row.get("stand_datum"))
        return (P.fmt_date(d) + (" – veraltet" if row.get("_stand_alt") else "")) if d else ""
    return None


def row_class(entity, row):
    if entity != "vorsorge":
        return None
    if row.get("status") == BEENDET:
        return "muted"
    return "warn" if row.get("_stand_alt") else ""


def detail_extra(entity, row, ctx):
    if entity != "vorsorge":
        return None
    hinweise = []
    if row.get("_stand_alt"):
        hinweise.append(f"Der Stand ist älter als {STAND_ALT_MONATE} Monate – bitte die Werte aus der neuesten "
                        "Renteninformation bzw. Standmitteilung eintragen.")
    if row.get("vertrag_id") and _f(row.get("beitrag")):
        hinweise.append("Es ist ein Vertrag verknüpft – der eigene Beitrag hier zählt deshalb nicht, sondern der "
                        "Beitrag des Vertrags.")
    if row.get("art") in RENTEN_ARTEN and not row.get("_ist_rente") and row.get("status") != BEENDET:
        hinweise.append("Noch keine Rentenhöhe eingetragen – sie steht in der Renteninformation bzw. Standmitteilung.")
    if row.get("art") == RIESTER:
        hinweise.append("Riester: Damit die vollen Zulagen kommen, müssen jährlich 4 % des Vorjahres-Bruttos "
                        "(abzüglich Zulagen, mindestens 60 €) eingezahlt werden. Den Dauerzulagenantrag beim Anbieter "
                        "stellen.")
    return dict(beginn=row.get("_beginn"), rente=row.get("_rente"), netto=row.get("_netto"),
                kapital=row.get("_kapital"), ist_rente=row.get("_ist_rente"), beitrag=row.get("_beitrag"),
                jahre=ENTNAHME_JAHRE, abzug=round(ABZUG_RENTE * 100), hinweise=hinweise)


# ---------------------------------------------------------------------------- Übersicht je Person
def uebersicht(ctx):
    data, names, _ = ctx
    heute = P.TODAY()
    arbeit = P.ARBEIT_ARTEN
    personen = []
    for p in sorted(data.get("personen", []), key=lambda p: names["personen"].get(p["id"], "").lower()):
        bausteine = [r for r in data.get("vorsorge", []) if r.get("person_id") == p["id"]]
        einkommen = [e for e in data.get("einkommen", []) if e.get("person_id") == p["id"]
                     and e.get("status") != "beendet"]
        netto_heute = sum(e["_monat"] for e in einkommen if e.get("art") in arbeit)
        in_rente = any(e.get("art") == "Rente / Pension" for e in einkommen) or any(
            r.get("status") == AUSZAHLUNG for r in bausteine)
        if not bausteine and not netto_heute:
            continue
        aktiv = [r for r in bausteine if r.get("status") != BEENDET]
        rente_brutto = sum(r["_rente"] for r in aktiv if r["_ist_rente"])
        aus_kapital = sum(r["_rente"] for r in aktiv if not r["_ist_rente"])
        netto_alter = sum(r["_netto"] for r in aktiv)
        bedarf = netto_heute * BEDARF_QUOTE
        beginn = p.get("_rentenbeginn")
        hinweise = []
        if netto_heute and not any(r.get("art") in (GESETZLICH, BEAMTE) for r in aktiv):
            hinweise.append("Noch keine gesetzliche Rente bzw. Pension eingetragen – die Werte stehen in der "
                            "Renteninformation, die ab 27 jedes Jahr per Post kommt.")
        if not beginn:
            hinweise.append("Ohne Geburtsdatum kann das Portal den Rentenbeginn nicht berechnen "
                            "(unter Haushaltsmitglieder eintragen).")
        alt = [r for r in aktiv if r["_stand_alt"]]
        if alt:
            hinweise.append(f"{len(alt)} Baustein(e) mit veraltetem Stand – neue Werte eintragen.")
        personen.append(dict(
            p=p, name=names["personen"].get(p["id"], ""), bausteine=sorted(
                bausteine, key=lambda r: (r.get("status") == BEENDET, ARTEN.index(r["art"]) if r.get("art") in ARTEN
                                          else 99)),
            beginn=beginn, grenze=regelaltersgrenze(P.parse_date(p["geburtsdatum"])) if beginn else None,
            jahre_bis=round((beginn - heute).days / 365.25, 1) if beginn and beginn > heute else None,
            netto_heute=netto_heute, in_rente=in_rente, rente_brutto=rente_brutto, aus_kapital=aus_kapital,
            netto_alter=netto_alter, bedarf=bedarf, luecke=max(bedarf - netto_alter, 0.0) if bedarf else None,
            deckung=round(netto_alter / bedarf * 100) if bedarf else None,
            beitrag=sum(r["_beitrag"] for r in aktiv), wert=sum(_f(r.get("wert_aktuell")) for r in aktiv),
            hinweise=hinweise))
    return personen


def summen(ctx):
    rs = [r for r in ctx[0].get("vorsorge", []) if r.get("status") != BEENDET]
    return dict(anzahl=len(rs), beitrag=sum(r["_beitrag"] for r in rs),
                wert=sum(_f(r.get("wert_aktuell")) for r in rs),
                alt=sum(1 for r in rs if r["_stand_alt"]))


def notfall(ctx):
    rs = [r for r in ctx[0].get("vorsorge", []) if r.get("status") != BEENDET]
    return sorted(rs, key=lambda r: (ctx[1].get("personen", {}).get(r.get("person_id"), ""),
                                     ARTEN.index(r["art"]) if r.get("art") in ARTEN else 99))


# ---------------------------------------------------------------------------- Seiten
def register(portal):
    global P
    P = portal
    app = portal.app
    from flask import abort, render_template

    @app.route("/altersvorsorge")
    @P.login_required()
    def altersvorsorge_uebersicht():
        P.require_module(MODUL)
        if P.mod_level(MODUL) < 1:
            abort(403)
        ctx = P.filter_ctx(P.build_context())
        data, names, _ = ctx
        fr = [x for x in P.all_deadlines(ctx, MODUL) if x["tage"] is not None and x["tage"] <= 365]
        return render_template("altersvorsorge.html", personen=uebersicht(ctx), s=summen(ctx), names=names,
                               fristen=fr, heute=P.TODAY(), einkommen=P.perm("einkommen"),
                               quote=round(BEDARF_QUOTE * 100), abzug=round(ABZUG_RENTE * 100),
                               jahre=ENTNAHME_JAHRE, ohne_gewaehr=OHNE_GEWAEHR, GESETZLICH=GESETZLICH, DEPOT=DEPOT)
