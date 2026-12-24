"""
Zusätze zu Verträgen: Kündigungsschreiben zum Drucken und Beitragsverlauf (wann ist der Beitrag um wie viel gestiegen?).

Der Beitragsverlauf hängt fest am Vertrag und ist nur über ihn erreichbar – wer den Vertrag nicht sehen darf, sieht
auch den Verlauf nicht.
"""
import datetime as dt

P = None  # Portal-Modul (app.py), wird in register() gesetzt

ARTEN = {"frist": "fristgerecht zum Datum", "naechst": "zum nächstmöglichen Zeitpunkt",
         "sonder": "außerordentlich (mit Grund)"}


# ---------------------------------------------------------------------------- Beitragsverlauf
def _monat(beitrag, zahlweise):
    teiler = P.ZAHLWEISEN.get(zahlweise or "monatlich", 1)
    b = P.to_float(beitrag)
    return b / teiler if b is not None and teiler else None


def _eintraege(db, vid):
    return [dict(r) for r in db.execute("SELECT * FROM beitragsverlauf WHERE vertrag_id=? ORDER BY gueltig_ab, id",
                                        (vid,))]


def _speichern(db, vid, ab, beitrag, zahlweise):
    db.execute("DELETE FROM beitragsverlauf WHERE vertrag_id=? AND gueltig_ab=?", (vid, ab))
    db.execute("INSERT INTO beitragsverlauf (vertrag_id, gueltig_ab, beitrag, zahlweise, created) VALUES (?,?,?,?,?)",
               (vid, ab, beitrag, zahlweise, dt.datetime.now().isoformat(timespec="seconds")))


def merken(db, alt, neu):
    """Nach dem Speichern eines Vertrags: Hat sich der Beitrag geändert, kommt der neue in den Verlauf."""
    def wert(r):
        return P.to_float(r.get("beitrag")), r.get("zahlweise") or "monatlich"
    if wert(alt) == wert(neu) or wert(neu)[0] is None:
        return
    vid, heute = alt["id"], P.TODAY().isoformat()
    bisher = _eintraege(db, vid)
    if not bisher and wert(alt)[0] is not None:
        ab = alt.get("beginn") or (alt.get("created") or "")[:10]
        if ab and ab < heute:
            _speichern(db, vid, ab, alt["beitrag"], wert(alt)[1])
    davor = [e for e in _eintraege(db, vid) if e["gueltig_ab"] < heute]
    if davor and wert(davor[-1]) == wert(neu):  # Tippfehler am selben Tag korrigiert: kein neuer Schritt
        db.execute("DELETE FROM beitragsverlauf WHERE vertrag_id=? AND gueltig_ab=?", (vid, heute))
    elif davor or wert(alt)[0] is not None:
        _speichern(db, vid, heute, neu["beitrag"], wert(neu)[1])
    db.commit()


def verlauf(vertrag):
    """Zeilen für die Detailseite, neueste zuerst, mit Veränderung pro Monat gegenüber dem Eintrag davor."""
    zeilen = _eintraege(P.get_db(), vertrag["id"])
    if zeilen and P.to_float(vertrag.get("beitrag")) is not None and (
            P.to_float(zeilen[-1]["beitrag"]), zeilen[-1]["zahlweise"]) != (
            P.to_float(vertrag["beitrag"]), vertrag.get("zahlweise") or "monatlich"):
        zeilen.append(dict(id=None, gueltig_ab=None, beitrag=vertrag["beitrag"],
                           zahlweise=vertrag.get("zahlweise") or "monatlich"))
    vor = None
    for z in zeilen:
        z["monat"] = _monat(z["beitrag"], z["zahlweise"])
        z["diff"] = z["monat"] - vor if vor is not None and z["monat"] is not None else None
        z["prozent"] = z["diff"] / vor * 100 if z["diff"] is not None and vor else None
        vor = z["monat"] if z["monat"] is not None else vor
    gesamt = None
    if len(zeilen) > 1 and zeilen[0]["monat"] and zeilen[-1]["monat"] is not None:
        d = zeilen[-1]["monat"] - zeilen[0]["monat"]
        gesamt = dict(diff=d, prozent=d / zeilen[0]["monat"] * 100, seit=zeilen[0]["gueltig_ab"])
    return dict(zeilen=zeilen[::-1], gesamt=gesamt)


# ---------------------------------------------------------------------------- Kündigungsschreiben
def brief_text(art, zum, grund, widerruf):
    """Absätze des Briefs."""
    if art == "sonder":
        absaetze = ["hiermit kündige ich den oben genannten Vertrag außerordentlich "
                    + (f"zum {P.fmt_date(zum)}." if zum else "zum frühestmöglichen Zeitpunkt.")
                    + (f" Grund: {grund.rstrip('.')}." if grund else ""),
                    "Hilfsweise kündige ich den Vertrag ordentlich zum nächstmöglichen Zeitpunkt."]
    elif art == "frist" and zum:
        absaetze = [f"hiermit kündige ich den oben genannten Vertrag fristgerecht zum {P.fmt_date(zum)}, hilfsweise "
                    "zum nächstmöglichen Zeitpunkt."]
    else:
        absaetze = ["hiermit kündige ich den oben genannten Vertrag fristgerecht zum nächstmöglichen Zeitpunkt."]
    if widerruf:
        absaetze.append("Eine erteilte Einzugsermächtigung (SEPA-Lastschriftmandat) widerrufe ich zum Vertragsende.")
    absaetze.append("Bitte bestätigen Sie mir den Eingang dieser Kündigung und das Datum, zu dem der Vertrag endet, "
                    "schriftlich.")
    return absaetze


def register(portal):
    global P
    P = portal
    app = P.app
    from flask import abort, flash, redirect, render_template, request, session, url_for

    def vertrag_oder_404(vid):
        P.get_entity("vertraege")
        row = P.get_db().execute("SELECT * FROM vertraege WHERE id=?", (vid,)).fetchone()
        if not row:
            abort(404)
        row = dict(row)
        P.need("vertraege", 2, row)
        return row

    @app.route("/vertrag/<int:vid>/kuendigung", methods=["GET", "POST"])
    @P.login_required("editor")
    def vertrag_kuendigung(vid):
        v = vertrag_oder_404(vid)
        db, f = P.get_db(), request.form
        calc = P.contract_dates({**v, "status": "aktiv"})
        ich = db.execute("SELECT person_id FROM users WHERE id=?", (session["uid"],)).fetchone()
        person = db.execute("SELECT * FROM personen WHERE id=?", (v.get("person_id") or ich[0],)).fetchone()
        # Name und Adresse nur mit Recht für „Haushalt“ – die eigenen immer
        person = dict(person) if person and (P.entity_level("personen") >= 1 or person["id"] == ich[0]) else {}
        name = " ".join(x for x in (person.get("vorname"), person.get("nachname")) if x)
        zum = calc["ende"].isoformat() if calc["ende"] else ""
        w = dict(name=name, absender=person.get("adresse") or "", empfaenger=v.get("anbieter") or "",
                 empfaenger_adresse=v.get("anbieter_adresse") or "", datum=P.TODAY().isoformat(), zum=zum,
                 art="frist" if zum else "naechst", grund="", widerruf=bool(v.get("konto_id")), merken=True)
        if request.method == "POST":
            for k in ("name", "absender", "empfaenger", "empfaenger_adresse", "grund"):
                w[k] = f.get(k, "").replace("\r\n", "\n").strip()[:500]
            for k in ("datum", "zum"):
                d = P.parse_date(f.get(k))
                w[k] = d.isoformat() if d else ""
            w["art"] = f.get("art") if f.get("art") in ARTEN else "naechst"
            w["widerruf"], w["merken"] = bool(f.get("widerruf")), bool(f.get("merken"))
            if w["merken"]:  # Adressen für den nächsten Brief behalten
                now = dt.datetime.now().isoformat(timespec="seconds")
                if w["empfaenger_adresse"] != (v.get("anbieter_adresse") or ""):
                    db.execute("UPDATE vertraege SET anbieter_adresse=?, updated=? WHERE id=?",
                               (w["empfaenger_adresse"], now, vid))
                    P.audit("Geändert", "vertraege", vid, "Adresse des Anbieters")
                if person and P.entity_level("personen") >= 2 and w["absender"] != (person.get("adresse") or ""):
                    db.execute("UPDATE personen SET adresse=?, updated=? WHERE id=?",
                               (w["absender"], now, person["id"]))
                    P.audit("Geändert", "personen", person["id"], "Adresse")
                db.commit()
            if f.get("aktion") == "eintragen":
                ende = w["zum"] if w["art"] != "naechst" else ""
                db.execute("UPDATE vertraege SET status='gekündigt', gekuendigt_zum=?, updated=? WHERE id=?",
                           (ende, dt.datetime.now().isoformat(timespec="seconds"), vid))
                db.commit()
                P.audit("Gekündigt", "vertraege", vid, f"zum {P.fmt_date(ende)}" if ende else "Datum noch offen")
                flash("Vertrag als gekündigt eingetragen." + (
                    "" if ende else " Sobald der Anbieter das Vertragsende bestätigt, bitte „Gekündigt zum“ "
                                    "eintragen."), "ok")
                return redirect(url_for("entity_detail", entity="vertraege", rid=vid))
        return render_template("kuendigung.html", v=v, w=w, calc=calc, arten=ARTEN, titel=P.display_name("vertraege", v),
                               absaetze=brief_text(w["art"], w["zum"], w["grund"], w["widerruf"]))

    @app.route("/vertrag/<int:vid>/beitrag", methods=["POST"])
    @P.login_required("editor")
    def beitrag_nachtragen(vid):
        v = vertrag_oder_404(vid)
        db = P.get_db()
        ziel = url_for("entity_detail", entity="vertraege", rid=vid) + "#beitraege"
        loeschen = P.to_int(request.form.get("loeschen"), None)
        if loeschen:
            db.execute("DELETE FROM beitragsverlauf WHERE id=? AND vertrag_id=?", (loeschen, vid))
            db.commit()
            P.audit("Beitragsverlauf: Eintrag gelöscht", "vertraege", vid)
            return redirect(ziel)
        ab, betrag = P.parse_date(request.form.get("ab")), P.to_float(request.form.get("beitrag"))
        zw = request.form.get("zahlweise")
        if not ab or betrag is None or betrag < 0 or zw not in P.ZAHLWEISEN:
            flash("Bitte Datum und Beitrag angeben.", "error")
        elif ab > P.TODAY():
            flash("Das Datum liegt in der Zukunft. Den neuen Beitrag bitte eintragen, sobald er gilt.", "error")
        else:
            _speichern(db, vid, ab.isoformat(), f"{betrag:.2f}", zw)
            db.commit()
            P.audit("Beitragsverlauf ergänzt", "vertraege", vid, f"ab {P.fmt_date(ab)}: {P.fmt_money(betrag)} {zw}")
            flash("Beitrag im Verlauf gespeichert. Der aktuelle Beitrag des Vertrags bleibt unverändert.", "ok")
        return redirect(ziel)
