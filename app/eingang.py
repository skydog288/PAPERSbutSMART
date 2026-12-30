"""Paperless-Eingang, Rechnungsvorschläge und Uploads."""
import io
import re
import secrets
from uuid import UUID
import json

from flask import abort, flash, redirect, render_template, request, session, url_for
from PIL import Image, ImageOps

P = None


def frei(nr):
    return nr not in belegt()


def belegt():
    db = P.get_db()
    ids = {r[0] for r in db.execute("SELECT paperless_id FROM belege")}
    for r in db.execute("SELECT daten FROM papierkorb"):
        ids.update(b["paperless_id"] for b in json.loads(r[0]).get("belege", []))
    return ids


def rechnung(nr):
    if not P.user_rights()["admin"] or not frei(nr):
        abort(403)
    d = P.paperless_request(f"/api/documents/{nr}/")
    meta = P._pl_doc(d, P.paperless_correspondents())
    text = d.get("content") or ""
    datum = re.search(r"Rechnungsdatum\s*:?\s*(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})", text, re.I)
    tag = (P.parse_date(datum[1]) if datum else None) or P.parse_date(meta["datum"])
    summen = set(re.findall(
        r"\b(?:Rechnungsbetrag|Gesamtbetrag|Endbetrag|zu zahlen|Bruttobetrag|Gesamtsumme)"
        r"\s*:?\s*(?:EUR|€)?\s*(\d{1,3}(?:\.\d{3})*,\d\d|\d+[.,]\d\d)(?!\d)", text, re.I))
    return meta, dict(bezeichnung=meta["titel"], haendler=meta["korrespondent"],
                      datum=tag.isoformat() if tag else "", betrag=P.to_float(summen.pop()) if len(summen) == 1 else "",
                      sichtbarkeit=P.PRIVAT)


def vorschlaege(d, meta, vertraege):
    text = " ".join((meta["titel"], meta["korrespondent"], d.get("content") or "")).casefold()
    kandidaten = []
    for v in vertraege:
        for feld, grund in (("vertragsnummer", "Vertragsnummer"), ("kundennummer", "Kundennummer"),
                            ("anbieter", "Anbieter")):
            wort = (v.get(feld) or "").strip().casefold()
            if len(wort) >= 4 and re.search(r"(?<!\w)" + re.escape(wort) + r"(?!\w)", text):
                kandidaten.append((v, grund))
                break
    return kandidaten


def datei(f):
    if not f:
        raise P.PaperlessError("Bitte einen Beleg auswählen.")
    limit = 15 * 1024**2
    data = f.read(limit + 1)
    if len(data) > limit:
        raise P.PaperlessError("Der Beleg darf höchstens 15 MiB groß sein.")
    if data.startswith(b"%PDF-") and b"%%EOF" in data[-4096:]:
        typ, ext = "application/pdf", "pdf"
    else:
        try:
            with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as bild:
                if bild.width * bild.height > 25000000:
                    raise ValueError()
                ziel = io.BytesIO()
                foto = ImageOps.exif_transpose(bild).convert("RGB")
                foto.info.clear()
                foto.save(ziel, format="JPEG", quality=92)
                data = ziel.getvalue()
                typ, ext = "image/jpeg", "jpg"
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
            raise P.PaperlessError("Bitte PDF, JPEG oder PNG auswählen. Fotos bis 25 Megapixel.")
    rand = secrets.token_hex(24)
    kopf = (f'--{rand}\r\nContent-Disposition: form-data; name="document"; filename="Beleg.{ext}"\r\n'
            f'Content-Type: {typ}\r\n\r\n')
    return kopf.encode() + data + f"\r\n--{rand}--\r\n".encode(), f"multipart/form-data; boundary={rand}"


def ergebnis(task):
    res = P.paperless_request("/api/tasks/", {"task_id": task}, timeout=6)
    liste = res.get("results", []) if isinstance(res, dict) else res
    for job in liste:
        if not isinstance(job, dict) or job.get("task_id") != task:
            continue
        status = str(job.get("status")).upper()
        if status in ("PENDING", "STARTED", "RETRY", "RECEIVED", "QUEUED", "RUNNING"):
            return None
        ids = job.get("related_document_ids") or [job.get("related_document")]
        if status == "SUCCESS" and isinstance(ids, list) and len(ids) == 1 and P.to_int(ids[0], 0) > 0:
            return int(ids[0])
        raise P.PaperlessError("Keine eindeutige Zuordnung. Bitte in Paperless auf Duplikate oder Fehler prüfen.")
    return None


def register(portal):
    global P
    P = portal

    @P.app.route("/admin/paperless/eingang")
    @P.login_required("admin")
    def pl_eingang():
        seite = max(1, P.to_int(request.args.get("seite"), 1))
        docs, weiter = [], False
        try:
            res = P.paperless_request("/api/documents/", dict(page=seite, page_size=20, ordering="-added",
                                      fields="id,title,created,correspondent,content"))
            weiter = bool(res.get("next"))
            gesperrt = belegt()
            vertraege = P.build_context()[0].get("vertraege", []) if P.perm("vertraege", 2) else []
            corr = P.paperless_correspondents()
            for d in res["results"]:
                if d["id"] not in gesperrt:
                    meta = P._pl_doc(d, corr)
                    docs.append(dict(meta, treffer=vorschlaege(d, meta, vertraege)))
        except P.PaperlessError as e:
            flash(str(e), "error")
        return render_template("eingang.html", docs=docs, seite=seite, weiter=weiter)

    @P.app.route("/e/<entity>/<int:rid>/papier", methods=["POST"])
    @P.login_required("editor")
    def pl_aktion(entity, rid):
        if entity not in P.BELEG_ENTITIES or entity not in P.ENTITIES:
            abort(404)
        db = P.get_db()

        def ziel():
            row = db.execute(f"SELECT * FROM {entity} WHERE id=?", (rid,)).fetchone()
            if not row:
                abort(404)
            P.need(entity, 2, dict(row))
            return P._stand(dict(row))

        stand = ziel()
        key = f"pl:{entity}:{rid}"
        aktion = request.form.get("aktion")
        back = url_for("entity_detail", entity=entity, rid=rid) + "#belege"
        try:
            if aktion == "pruefen":
                nr = P.to_int(request.form.get("nr"), 0)
                if not db.execute("SELECT 1 FROM belege WHERE entity=? AND entity_id=? AND paperless_id=?",
                                  (entity, rid, nr)).fetchone():
                    abort(404)
                P.paperless_request(f"/api/documents/{nr}/", {"fields": "id"})
                flash(f"Beleg #{nr} ist erreichbar.", "ok")
            elif aktion == "senden" and key not in session:
                task = P.paperless_request("/api/documents/post_document/", upload=datei(request.files.get("datei")),
                                           timeout=25)
                if isinstance(task, dict):
                    task = task.get("task_id")
                try:
                    task = str(UUID(str(task)))
                except ValueError:
                    raise P.PaperlessError("Keine Auftragsnummer erhalten. Bitte zuerst in Paperless nachsehen.")
                session[key] = [task, stand]
                P.audit("Beleg an Paperless gesendet", entity, rid)
            elif aktion == "stop":
                session.pop(key, None)
            elif aktion == "status" and key in session:
                task, alt = session[key]
                nr = ergebnis(task)
                if not nr:
                    return "", 202
                meta = P._pl_doc(P.paperless_request(f"/api/documents/{nr}/"), P.paperless_correspondents())
                db.execute("BEGIN IMMEDIATE")
                if alt != ziel() or not frei(nr):
                    db.rollback()
                    raise P.PaperlessError("Eintrag geändert oder Dokument schon zugeordnet. Bitte manuell prüfen.")
                session.pop(key)
                P.beleg_speichern(entity, rid, nr, meta)
                return "", 204
            else:
                abort(400)
        except P.PaperlessError as e:
            meldung = str(e) if not isinstance(e, P.PaperlessFehlt) else (
                "Paperless findet den Beleg nicht. Bitte Löschung oder Zugriffsrechte prüfen.")
            if aktion == "status":
                return meldung, 409, {"Content-Type": "text/plain; charset=utf-8"}
            flash(meldung, "error")
        return redirect(back)
