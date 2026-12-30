(function () {
  "use strict";
  var csrf = (document.querySelector('meta[name="csrf"]') || {}).content;

  // Tabellenzeilen anklickbar
  document.querySelectorAll("tr[data-href]").forEach(function (tr) {
    tr.addEventListener("click", function (e) {
      if (e.target.closest("a, button, input, select, form")) return;
      window.location = tr.dataset.href;
    });
  });

  // Sicherheitsabfragen
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) { if (!confirm(f.dataset.confirm)) e.preventDefault(); });
  });
  document.querySelectorAll("a[data-confirm]").forEach(function (a) {
    a.addEventListener("click", function (e) { if (!confirm(a.dataset.confirm)) e.preventDefault(); });
  });

  // Menü am Handy auf- und zuklappen
  var navBtn = document.querySelector(".navtoggle");
  if (navBtn) {
    navBtn.addEventListener("click", function () {
      var open = document.getElementById("sidebar").classList.toggle("open");
      navBtn.setAttribute("aria-expanded", open ? "true" : "false");
      navBtn.textContent = open ? "✕ Schließen" : "☰ Menü";
    });
  }

  // Selects mit automatischem Absenden
  document.querySelectorAll("select[data-autosubmit], input[type=checkbox][data-autosubmit]").forEach(function (s) {
    s.addEventListener("change", function () { s.form.submit(); });
  });

  // PIN/PUK anzeigen (wird serverseitig protokolliert), nach 30 s wieder verbergen
  document.querySelectorAll(".secret").forEach(function (box) {
    var val = box.querySelector(".secret-val");
    var btn = box.querySelector(".js-reveal");
    var copy = box.querySelector(".js-copy");
    var timer, plain = null;
    function hide() {
      val.textContent = "••••••"; box.classList.remove("shown");
      btn.textContent = "Anzeigen"; copy.hidden = true; plain = null;
    }
    btn.addEventListener("click", function () {
      if (plain !== null) { hide(); clearTimeout(timer); return; }
      fetch(box.dataset.url, { method: "POST", headers: { "X-CSRF": csrf }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          plain = d.value; val.textContent = plain || "(leer)"; box.classList.add("shown");
          btn.textContent = "Verbergen"; copy.hidden = false;
          clearTimeout(timer); timer = setTimeout(hide, 30000);
        })
        .catch(function () { alert("Wert konnte nicht geladen werden (Sitzung abgelaufen?)."); });
    });
    copy.addEventListener("click", function () {
      if (plain === null) return;
      navigator.clipboard.writeText(plain).then(function () {
        copy.textContent = "Kopiert ✓";
        setTimeout(function () { copy.textContent = "Kopieren"; }, 1500);
      });
    });
  });

  // Eingaben für Geheimfelder sichtbar machen
  document.querySelectorAll(".js-show-secrets").forEach(function (cb) {
    cb.addEventListener("change", function () {
      document.querySelectorAll(".js-secret-input").forEach(function (i) { i.type = cb.checked ? "text" : "password"; });
    });
  });
})();

// Text in die Zwischenablage kopieren
document.querySelectorAll(".js-copytext").forEach(function (b) {
  b.addEventListener("click", function () {
    navigator.clipboard.writeText(b.dataset.text).then(function () {
      b.textContent = "Kopiert ✓"; setTimeout(function () { b.textContent = "Kopieren"; }, 1500);
    });
  });
});

// Großansicht für Fotos
(function () {
  var links = Array.prototype.slice.call(document.querySelectorAll(".js-lightbox"));
  if (!links.length) return;
  var box = document.createElement("div");
  box.className = "lightbox"; box.hidden = true;
  box.innerHTML = '<button class="lb-close" title="Schließen">✕</button><button class="lb-prev">‹</button>' +
    '<figure><img alt=""><figcaption></figcaption></figure><button class="lb-next">›</button>' +
    '<a class="lb-dl btn small" download>⬇ Original</a>';
  document.body.appendChild(box);
  var img = box.querySelector("img"), cap = box.querySelector("figcaption"), dl = box.querySelector(".lb-dl"), idx = 0;
  function show(i) {
    idx = (i + links.length) % links.length;
    img.src = links[idx].href; cap.textContent = links[idx].dataset.caption || "";
    dl.href = links[idx].href + "?download=1"; box.hidden = false;
  }
  function close() { box.hidden = true; img.src = ""; }
  links.forEach(function (a, i) { a.addEventListener("click", function (e) { e.preventDefault(); show(i); }); });
  box.querySelector(".lb-close").addEventListener("click", close);
  box.querySelector(".lb-prev").addEventListener("click", function () { show(idx - 1); });
  box.querySelector(".lb-next").addEventListener("click", function () { show(idx + 1); });
  box.addEventListener("click", function (e) { if (e.target === box) close(); });
  document.addEventListener("keydown", function (e) {
    if (box.hidden) return;
    if (e.key === "Escape") close();
    if (e.key === "ArrowLeft") show(idx - 1);
    if (e.key === "ArrowRight") show(idx + 1);
  });
})();

// Anzahl gewählter Fotos anzeigen
document.querySelectorAll(".js-fileinput").forEach(function (inp) {
  inp.addEventListener("change", function () {
    var t = inp.parentNode.querySelector(".dz-text");
    if (inp.files.length) t.innerHTML = "✓ " + inp.files.length + " Foto(s) ausgewählt – jetzt „Hochladen“ klicken";
  });
});

// Drucken
document.querySelectorAll(".js-print").forEach(function (b) { b.addEventListener("click", function () { window.print(); }); });

// Rechte-Matrix: Vorlagen und Administrator
document.querySelectorAll(".rechte").forEach(function (box) {
  var admin = box.querySelector(".js-admin"), vorlage = box.querySelector(".js-vorlage");
  function sync() {
    box.querySelectorAll(".js-r").forEach(function (r) { r.disabled = admin.checked; });
    box.querySelector(".rmatrix").classList.toggle("disabled", admin.checked);
  }
  admin.addEventListener("change", sync);
  vorlage.addEventListener("change", function () {
    var o = vorlage.selectedOptions[0];
    if (!o || !o.value) return;
    if (o.value === "__admin") { admin.checked = true; sync(); return; }
    admin.checked = false;
    var r = JSON.parse(o.dataset.rechte || "{}");
    box.querySelectorAll(".js-r").forEach(function (inp) {
      var m = inp.name.slice(2);
      inp.checked = (r[m] || "") === inp.value;
    });
    sync();
  });
  sync();
});

// Module-Seite: Karte sofort hell/dunkel schalten
document.querySelectorAll(".modcard .switch input").forEach(function (cb) {
  cb.addEventListener("change", function () {
    var card = cb.closest(".modcard");
    card.classList.toggle("on", cb.checked); card.classList.toggle("off", !cb.checked);
  });
});

// Verträge: Abschnitt „Versicherung“ nur bei Versicherungen bzw. KFZ zeigen
(function () {
  var kat = document.querySelector("form.form select[name=kategorie]");
  var sparte = document.querySelector("form.form select[name=sparte]");
  var teile = document.querySelectorAll("form.form [data-gruppe=vers]");
  if (!kat || !teile.length) return;
  function pruefen() {
    var zeigen = kat.value === "Versicherung" || kat.value === "KFZ" || (sparte && sparte.value);
    teile.forEach(function (t) { t.hidden = !zeigen; });
  }
  kat.addEventListener("change", pruefen);
  pruefen();
})();

// Seitenleiste: aufgeklappte Gruppen merken (nur in diesem Browser)
(function () {
  var gruppen = document.querySelectorAll(".sidebar .nav-mod");
  if (!gruppen.length) return;
  var KEY = "hp-nav-offen", offen = [];
  try { offen = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { offen = []; }
  gruppen.forEach(function (d) {
    if (offen.indexOf(d.dataset.mod) !== -1) d.open = true;
    d.addEventListener("toggle", function () {
      var liste = [];
      gruppen.forEach(function (x) { if (x.open && !x.querySelector("a.active")) liste.push(x.dataset.mod); });
      try { localStorage.setItem(KEY, JSON.stringify(liste)); } catch (e) { /* egal */ }
    });
  });
  var aktiv = document.querySelector(".sidebar nav a.active");
  if (aktiv && aktiv.scrollIntoView && window.innerWidth > 860) aktiv.scrollIntoView({ block: "nearest" });
})();

// „⋯ Mehr“-Menüs: beim Klick daneben oder mit Esc schließen
(function () {
  var menus = document.querySelectorAll("details.mehr");
  if (!menus.length) return;
  document.addEventListener("click", function (e) {
    menus.forEach(function (m) { if (m.open && !m.contains(e.target)) m.open = false; });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") menus.forEach(function (m) { m.open = false; });
  });
})();

// Handy: breite Tabellen (Übersicht je Person, Notfallordner) als Karten zeigen – Überschriften aus dem Tabellenkopf
(function () {
  document.querySelectorAll(".nf table.table, table.bilanz-personen").forEach(function (t) {
    var kopf = Array.prototype.map.call(t.querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
    t.querySelectorAll("tbody tr").forEach(function (tr) {
      Array.prototype.forEach.call(tr.children, function (td, i) { if (kopf[i]) td.dataset.label = kopf[i]; });
    });
    t.classList.add("karten");
  });
})();

// Verlauf (Liniendiagramm): Wert und Datum beim Zeigen, Antippen oder mit den Pfeiltasten
document.querySelectorAll(".js-verlauf").forEach(function (box) {
  var svg = box.querySelector("svg"), zeiger = svg.querySelector(".zeiger"), info = box.querySelector(".verlauf-info");
  var punkte = Array.prototype.slice.call(svg.querySelectorAll(".punkt")), akt = -1;
  function weg() {
    if (akt >= 0) punkte[akt].classList.remove("aktiv");
    akt = -1; info.hidden = true; zeiger.setAttribute("visibility", "hidden");
  }
  function zeige(i) {
    if (akt >= 0) punkte[akt].classList.remove("aktiv");
    akt = Math.max(0, Math.min(punkte.length - 1, i));
    var p = punkte[akt], x = p.cx.baseVal.value, r = svg.getBoundingClientRect(), k = r.width / svg.viewBox.baseVal.width;
    p.classList.add("aktiv");
    zeiger.setAttribute("x1", x); zeiger.setAttribute("x2", x); zeiger.setAttribute("visibility", "visible");
    info.querySelector("strong").textContent = p.dataset.wert;
    info.querySelector("span").textContent = p.dataset.datum;
    info.hidden = false;
    var halb = info.offsetWidth / 2;
    info.style.left = Math.max(halb, Math.min(r.width - halb, x * k)) + "px";
    info.style.top = (p.cy.baseVal.value * k > info.offsetHeight + 14 ? p.cy.baseVal.value * k - info.offsetHeight - 12
                                                                       : p.cy.baseVal.value * k + 14) + "px";
  }
  function naechster(e) {
    var r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * svg.viewBox.baseVal.width, best = 0;
    punkte.forEach(function (p, i) {
      if (Math.abs(p.cx.baseVal.value - x) < Math.abs(punkte[best].cx.baseVal.value - x)) best = i;
    });
    zeige(best);
  }
  svg.addEventListener("pointermove", naechster);
  svg.addEventListener("pointerdown", naechster);
  svg.addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") weg(); });
  svg.addEventListener("focus", function () { if (akt < 0) zeige(punkte.length - 1); });
  svg.addEventListener("blur", weg);
  svg.addEventListener("keydown", function (e) {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); zeige(akt + (e.key === "ArrowLeft" ? -1 : 1)); }
    if (e.key === "Escape") weg();
  });
});

// Paperless verarbeitet Uploads im Hintergrund. Nur mit offener Detailseite nachfragen.
document.querySelectorAll("form[data-papier]").forEach(function (form) {
  let versuche = 0;
  async function pruefen() {
    const daten = new FormData(form);
    daten.set("aktion", "status");
    try {
      const antwort = await fetch(form.action, {method: "POST", body: daten});
      if (antwort.status === 202 && ++versuche < 30) {
        setTimeout(pruefen, 3000);
        return;
      }
      if (antwort.status === 204 || antwort.redirected) {
        location.reload();
        return;
      }
      if (antwort.status === 409) {
        form.querySelector("span").textContent = await antwort.text();
        return;
      }
    } catch (e) { /* Eine manuelle Wiederholung bleibt möglich. */ }
    form.querySelector("span").textContent = "Noch keine Bestätigung. Zum erneuten Prüfen Seite neu laden.";
  }
  setTimeout(pruefen, 1500);
});

document.querySelectorAll("button[data-foto]").forEach(function (button) {
  const feld = button.form.querySelector('input[type="file"]');
  if (!("capture" in feld)) return;
  button.hidden = false;
  button.addEventListener("click", function () {
    const kamera = document.createElement("input");
    kamera.type = "file";
    kamera.accept = "image/jpeg,image/png";
    kamera.capture = "environment";
    kamera.onchange = function () {
      if (kamera.files.length) feld.files = kamera.files;
    };
    kamera.click();
  });
});
