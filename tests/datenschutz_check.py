"""
Datenschutz-Prüfung: Stellt sicher, dass im Repo keine persönlichen Daten stehen.

Geprüft werden alle eingecheckten Dateien auf echte Domains, E-Mail-Adressen, IP-Adressen,
IBANs, Telefonnummern, Zugangsschlüssel und Bild-Metadaten (z. B. GPS).
Zusätzlich die Begriffe aus der Datei `.datenschutz-sperrliste` (wird NICHT eingecheckt, eine Zeile je Begriff,
z. B. echte Namen, Arbeitgeber, eigene Domains).

Aufruf:  python tests/datenschutz_check.py             (läuft auch automatisch auf GitHub)
         python tests/datenschutz_check.py --historie  (zusätzlich alle früheren Versionen und Commit-Texte –
                                                        vor dem Veröffentlichen des Repos ausführen)
"""
import os
import re
import subprocess
import sys

WURZEL = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Erlaubte Beispiel-Adressen und öffentliche Dienste, die in Doku/Platzhaltern vorkommen dürfen
ERLAUBTE_DOMAINS = {"example.com", "example.org", "example.net", "beispiel.de", "localhost", "w3.org",
                    "bitwarden.com", "bitwarden.eu", "github.com", "api.github.com", "ghcr.io",
                    "anthropic.com", "claude.ai", "claude.com"}  # letzte drei: Mitautor-Zeile in Commits
ERLAUBTE_IBANS = {"DE89370400440532013000"}  # offizielles Muster
ERLAUBTE_TELEFON = {"0123 456789"}
TLDS = r"(?:de|com|net|org|eu|io|dev|biz|ch|at|nl|uk|me|cloud|online|site|xyz)"

REGELN = [
    ("Domain", re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+" + TLDS + r"\b", re.I)),
    ("E-Mail", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("IP-Adresse", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")),
    ("Telefon", re.compile(r"(?:\+|00)49[\d /-]{6,}|\b0\d{2,4}[ /-]\d{3,}(?:[ -]\d+)?\b")),
    ("Zugangsschlüssel", re.compile(r"github_pat_\w{10,}|\bgh[pousr]_\w{20,}|AKIA[0-9A-Z]{16}|"
                                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bxox[bap]-\w{10,}")),
]
ERLAUBTE_IPS = {"0.0.0.0", "127.0.0.1"}
TEXT_ENDUNGEN = (".py", ".html", ".js", ".css", ".md", ".yml", ".yaml", ".txt", ".svg", ".toml", ".cfg", ".ini",
                 ".json", "Dockerfile", ".gitignore", ".dockerignore", ".sh", ".ps1", ".example")
BILD_ENDUNGEN = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def dateien():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=WURZEL, capture_output=True, text=True, check=True).stdout
        return [f for f in out.splitlines() if f]
    except (OSError, subprocess.CalledProcessError):  # ohne git: alle Dateien außer Laufzeitdaten
        res = []
        for d, sub, files in os.walk(WURZEL):
            sub[:] = [s for s in sub if s not in (".git", "data", "__pycache__", "node_modules")]
            res += [os.path.relpath(os.path.join(d, f), WURZEL) for f in files]
        return res


def erlaubt(art, treffer):
    t = treffer.strip()
    if art == "Domain":
        t = t.lower()
        return any(t == d or t.endswith("." + d) for d in ERLAUBTE_DOMAINS)
    if art == "E-Mail":
        dom = t.split("@", 1)[1].lower()
        return dom.endswith(".test") or any(dom == d or dom.endswith("." + d) for d in ERLAUBTE_DOMAINS)
    if art == "IP-Adresse":
        teile = t.split(".")
        if any(int(x) > 255 for x in teile):
            return True  # z. B. Versionsnummern
        return t in ERLAUBTE_IPS
    if art == "IBAN":
        return t.replace(" ", "") in ERLAUBTE_IBANS or not re.search(r"\d{10}", t.replace(" ", ""))
    if art == "Telefon":
        return t in ERLAUBTE_TELEFON
    return False


def sperrliste():
    pfad = os.path.join(WURZEL, ".datenschutz-sperrliste")
    if not os.path.exists(pfad):
        return []
    with open(pfad, encoding="utf-8") as f:
        return [z.strip() for z in f if z.strip() and not z.startswith("#")]


def bild_metadaten(pfad):
    try:
        from PIL import Image
    except ImportError:
        return []
    funde = []
    with Image.open(pfad) as img:
        if img.getexif():
            funde.append("EXIF-Daten (z. B. Kamera, Ort, Datum)")
        for k in ("Author", "Copyright", "Comment", "Description", "comment"):
            if img.info.get(k):
                funde.append(f"Bild-Info „{k}“")
    return funde


def zeile_pruefen(zeile, begriffe):
    funde = []
    for art, rx in REGELN:
        for m in rx.finditer(zeile):
            if not erlaubt(art, m.group(0)):
                funde.append((art, m.group(0)))
    for b, rx in begriffe:
        if rx.search(zeile):
            funde.append(("Sperrliste", b))
    return funde


def begriffe_laden():
    return [(b, re.compile(re.escape(b), re.I)) for b in sperrliste()]


def historie_pruefen():
    """Alle Commits (Texte und Änderungen) aller Branches. Gelöschte Angaben stehen dort weiterhin –
    wer das Repo öffentlich macht, veröffentlicht auch die Historie."""
    begriffe = begriffe_laden()
    out = subprocess.run(["git", "log", "--all", "-p", "--no-color", "--format=@@COMMIT %h %an %ae%n%B"],
                         cwd=WURZEL, capture_output=True, text=True, errors="replace", check=True).stdout
    funde, commit, datei = set(), "?", ""
    for zeile in out.splitlines():
        if zeile.startswith("@@COMMIT "):
            commit = zeile.split()[1]
            datei = "Commit-Text"
            zeile = zeile.split(" ", 2)[2]  # Name und Mail des Autors mitprüfen
        elif zeile.startswith("diff --git "):
            datei = zeile.rsplit(" b/", 1)[-1]
            continue
        elif zeile.startswith(("+++", "---", "index ", "@@ ")):
            continue
        if datei.endswith("datenschutz_check.py"):
            continue
        for art, wert in zeile_pruefen(zeile, begriffe):
            funde.add((commit, datei, art, wert))
    return sorted(funde)


def pruefen():
    funde = []
    begriffe = begriffe_laden()
    for rel in dateien():
        pfad = os.path.join(WURZEL, rel)
        if not os.path.isfile(pfad) or rel.endswith("datenschutz_check.py"):
            continue
        if rel.lower().endswith(BILD_ENDUNGEN):
            funde += [(rel, 0, "Bild", f) for f in bild_metadaten(pfad)]
            continue
        if not rel.endswith(TEXT_ENDUNGEN):
            continue
        with open(pfad, encoding="utf-8", errors="replace") as f:
            for nr, zeile in enumerate(f, 1):
                funde += [(rel, nr, art, wert) for art, wert in zeile_pruefen(zeile, begriffe)]
    return funde


if __name__ == "__main__":
    ergebnis = pruefen()
    if ergebnis:
        print(f"{len(ergebnis)} mögliche persönliche Angabe(n) gefunden:")
        for rel, nr, art, wert in ergebnis:
            print(f"  {rel}:{nr}  [{art}]  {wert}")
        print("\nBitte durch neutrale Beispiele ersetzen (siehe CLAUDE.md, Abschnitt „Keine persönlichen Daten“).")
        sys.exit(1)
    print(f"Datenschutz-Prüfung bestanden ({len(dateien())} Dateien, {len(sperrliste())} eigene Suchbegriffe).")
    if "--historie" in sys.argv:
        alt = historie_pruefen()
        if alt:
            print(f"\nIn der Git-Historie (frühere Versionen, Commit-Texte) stehen noch {len(alt)} Angabe(n):")
            for commit, datei, art, wert in alt:
                print(f"  {commit}  {datei}  [{art}]  {wert}")
            print("\nVor dem Veröffentlichen die Historie neu anfangen – siehe CLAUDE.md, Abschnitt „Veröffentlichen“.")
            sys.exit(2)
        print("Git-Historie geprüft: keine persönlichen Angaben gefunden.")
