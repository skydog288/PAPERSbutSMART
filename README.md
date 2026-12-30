# PAPERSbutSMART

Selbst gehostete, private Haushaltsverwaltung im **Navy/Orange-Design**. Sie läuft als Docker-Container mit gemeinsamem Login für zwei (oder mehr) Personen, 2FA, Paperless-Anbindung, Fristen im iPhone-Kalender und Erinnerungen per Mail.

| Modul | Schalter | Inhalt | Stand |
|---|---|---|---|
| **Haushalt** | `core` | Haushaltsmitglieder, Benutzer & Rechte | ✅ Phase 1 |
| **Konten & Karten** | `konten` | Girokonten, Tagesgeld, Kreditkarten, Depots mit Inhaber(n), IBAN verschlüsselt, Abbuchungen je Konto, Kartenablauf als Frist | ✅ 1.1 |
| **Arbeit & Einkommen** | `einkommen` | Arbeitsverträge (mehrere pro Person), Rente, Minijob, Kindergeld …; Einnahmen gegen Ausgaben in der Übersicht | ✅ 1.2 |
| **Verträge & Fristen** | `vertraege` | Alle Verträge mit Kosten, Laufzeit, Kündigungsfrist, Bitwarden-Link, Paperless-Dokumenten; Termine & Erinnerungen | ✅ Phase 1 |
| **Versicherungen** | `versicherungen` | Sparte, Deckung, Selbstbeteiligung, Schaden-Hotline; Schadenfälle mit Fotos; Lückencheck | ✅ 1.3 |
| **KFZ** | `kfz` | Fahrzeuge (mehrere pro Person), HU/AU, Inspektion nach Datum oder km, Reifenwechsel, Werkstatt, Tankbuch, Kosten pro Monat und pro km | ✅ 1.5 |
| **Immobilien** | `immobilien` | Gemietetes Zuhause und vermietete Objekte: Mietverträge, Mieteingänge, Kosten, Darlehen mit Zinsbindung, Nebenkostenabrechnung, Jahresübersicht für die Steuer (Anlage V), Zählerstände | ✅ 1.4 |
| **Rechnungen** | `rechnungen` | Kaufbelege mit Garantie- und Rückgabe-Erinnerung; Werbungskosten, Krankheitskosten, Handwerker und haushaltsnahe Dienstleistungen (§ 35a) mit Jahresübersicht und CSV für die Steuer | ✅ 1.7 |
| **Altersvorsorge** | `altersvorsorge` | Gesetzliche Rente, Zusatzversorgung, Betriebsrente, Riester/Rürup, Depot je Person; Rentenbeginn, erwartete Rente, Rentenlücke | ✅ 1.9 |
| **Haushaltsbuch** | `haushaltsbuch` | Variable Ausgaben: Kontoumsätze per CSV-Import (Girokonto, Kreditkarte, PayPal) und von Hand, Kategorien mit Regeln, erkennt Verträge, Monatsbudgets | ✅ 1.10 |
| **Notfallordner** | `notfall` | Alles Wichtige für den Ernstfall auf einer Seite, druckbar/PDF; eigene Notfall-Infos | ✅ 1.3 |

## Was das Portal kann

### Verträge
- **Ein Vertrag für alles:** Versicherung, Strom, Internet, Handy, Streaming, Kredit, Riester … mit Kategorie, Anbieter, Vertragsnummer, Vertragsinhaber.
- **Kosten:** Beitrag und Zahlweise (monatlich bis jährlich). Das Portal rechnet alles auf **Kosten pro Monat und pro Jahr** um, auch nach Kategorie.
- **Fristen werden berechnet:** Aus Beginn, Mindestlaufzeit, Verlängerung und Kündigungsfrist ergeben sich das aktuelle Laufzeitende und der **letzte Kündigungstag**. Verträge, die sich verlängern, rechnet das Portal automatisch weiter.
  - *Verlängert sich um* `12` = jährlich (typisch bei Versicherungen), `1` = monatlich kündbar, `0` = endet von selbst (z. B. Festgeld, Riester bis Rentenbeginn).
  - Steht in der Police ein festes Datum („Ablauf 01.01.“), trägst du es unter *Laufzeitende (fest)* ein.
- **Noch zu zahlen:** In den Vertragsdetails steht, was bis zum Laufzeitende noch fällig wird, z. B. „699,30 € bis 29.02.2028 · 14 Zahlungen“. Berechnet wird das aus Vertragsbeginn, Zahlweise und Beitrag. Ohne Vertragsbeginn ist es eine Schätzung („ca.“).
- **Bitwarden:** Pro Vertrag ein Link zum passenden Tresor-Eintrag → Knopf „🔑 In Bitwarden öffnen“. Das Portal speichert **keine Passwörter**. So bleibt Bitwarden der einzige Ort dafür.
  - So kommst du an den Link: Bitwarden-Web-Tresor öffnen, Eintrag anklicken, Adresse oben aus dem Browser kopieren (`https://vault.bitwarden.com/#/vault?itemId=…` bzw. `vault.bitwarden.eu`).
- **Kundenportal:** Link zur Anmeldeseite des Anbieters.
- **✉️ Kündigungsschreiben:** Auf der Vertragsseite öffnet sich ein fertiger Brief mit Vertragsnummer, richtigem Datum und Adressen, zum Drucken oder als PDF. Möglich sind fristgerecht, zum nächstmöglichen Zeitpunkt und außerordentlich mit Grund. Danach lässt sich der Vertrag mit einem Klick als gekündigt eintragen. *Mustertext ohne Gewähr, keine Rechtsberatung.*
- **📈 Beitragsverlauf:** Ändert sich der Beitrag, merkt sich das Portal den alten und zeigt, wann er um wie viel gestiegen ist. Frühere Beiträge lassen sich nachtragen.
- **Dokumente aus Paperless** (Police, Rechnungen, Kündigungsbestätigung) mit Vorschaubild verknüpfen, siehe unten.

### Konten & Karten
- Girokonto, Gemeinschaftskonto, Tagesgeld, Kreditkarte, Depot, PayPal … jeweils mit **Kontoinhaber** und bei Gemeinschaftskonten einem **zweiten Inhaber**.
- **IBAN** wird verschlüsselt gespeichert. Jede Anzeige steht im Protokoll. Für Listen und Auswahlfelder gibt es zusätzlich „IBAN endet auf“.
- Bei jedem Vertrag wählst du unter **„Abbuchung von“** das Konto aus. Die Kontoseite zeigt dann alle Verträge, die dort abbuchen, und die Summe pro Monat und Jahr. Die Übersicht zeigt **Abbuchungen je Konto**.
- **Karte gültig bis** erscheint als Frist im Kalender, im iPhone-Abo und in den Mails.
- Links zu Online-Banking und zum Bitwarden-Eintrag. Zugangsdaten bleiben in Bitwarden.
- **Update von 1.0:** Die bisherige Freitext-Angabe „Abbuchung von“ wird beim Start automatisch als Konto angelegt und zugeordnet. Wer Verträge sehen oder pflegen durfte, bekommt dasselbe Recht für Konten (ab 1.2 auch für Einkommen).

### Arbeit & Einkommen
- Pro Person beliebig viele **Arbeitsverträge**, z. B. Hauptjob und Minijob. Dazu weitere Einnahmen wie Rente, Elterngeld, Kindergeld oder Mieteinnahmen.
- Erfasst werden Arbeitgeber, Tätigkeit, Beginn, Probezeit, Befristung, Kündigungsfrist, Wochenstunden, Urlaubstage, brutto und netto, die Anzahl der Gehälter (z. B. 13) und Sonderzahlungen. Dazu das Konto, auf dem das Gehalt eingeht.
- Das Portal rechnet alles auf einen **Durchschnitt netto pro Monat** um, 13. Gehalt und Sonderzahlungen eingeschlossen.
- Probezeitende, Befristung und Vertragsende erscheinen als Fristen.
- **Übersicht „Einnahmen und Ausgaben pro Monat“:** Einnahmen netto, feste Ausgaben (Verträge und Kontoführung), was übrig bleibt, und wie viel Prozent der Einnahmen für feste Ausgaben weggehen. Wer mehr als ein Einkommen hat, sieht es zusätzlich je Person aufgeschlüsselt.
- Gehälter lassen sich auf „nur für mich“ stellen. Wer Einkommen gar nicht sehen soll, bekommt unter *Benutzer & Rechte* kein Recht für „Arbeit & Einkommen“.

### Versicherungen
- Versicherungen sind ganz normale **Verträge** mit Kategorie „Versicherung“ (oder „KFZ“). Im Formular erscheint dann der Abschnitt **Versicherung**:
  - Sparte (z. B. Privathaftpflicht, Hausrat, Berufsunfähigkeit)
  - wer oder was versichert ist
  - Deckungssumme bzw. Leistung und Selbstbeteiligung
  - Schaden-Hotline und Vermittler
- **🛡 Übersicht & Check:** alle Versicherungen mit Beiträgen pro Jahr, Selbstbeteiligung, Kündigungstermin und Hotline. Dazu ein **Lückencheck**:
  - Privathaftpflicht vorhanden?
  - Berufsunfähigkeit für jede berufstätige Person? Das prüft er anhand von „Arbeit & Einkommen“.
  - Hausrat, Risikoleben, Wohngebäude und Auslandsreise-Kranken als Prüfpunkte
  - **doppelte** Verträge, z. B. zwei Privathaftpflichten
  - Das ist eine allgemeine Orientierung, keine Beratung.
- **Schadenfälle:**
  - Schadentag, Schadennummer, Status (gemeldet → in Bearbeitung → reguliert/abgelehnt), geforderter und erstatteter Betrag
  - **Fotos** vom Schaden, direkt mit dem Handy aufnehmbar
  - Dokumente aus Paperless
  - Mit **„Nachfragen am“** wird der Fall zur Frist (Kalender, iPhone-Abo, Mail).

### Immobilien
Jedes Objekt hat eine **Rolle**: *selbst gemietet* (ihr seid Mieter), *vermietet* (ihr seid Vermieter) oder *selbst genutzt (Eigentum)*. Je nach Rolle zeigt die Objektseite passende Knöpfe.
- **Objekt:** Adresse, Wohnfläche, Ansprechpartner (Vermieter bzw. Hausverwaltung, Hausmeister, Notdienste) und **Notfall-Angaben** wie Haupthahn, Sicherungskasten und Gas-Absperrung. Diese stehen auch im Notfallordner. Dazu Fotos (z. B. Übergabe) und Dokumente aus Paperless. Kaufdaten für die Abschreibung, Energieausweis als Frist.
- **Mietverträge** in beide Richtungen: Kaltmiete, Neben- und Heizkosten-Vorauszahlung, Kaution, Konto, Staffel- oder Indexmiete. Mit **„📈 Mieterhöhung erfassen“** werden neue Beträge übernommen und im **Mietverlauf** festgehalten. Die nächste Erhöhung bzw. Staffel erscheint als Frist.
- **💶 Mieteingänge** (vermietete Objekte): Monatsraster Soll/Ist. Ein Klick auf „offen“ = Miete eingegangen. Abweichende Beträge lassen sich bearbeiten. Was nach dem Fälligkeitstag noch offen ist, erscheint als Frist und auf der Startseite.
- **Kosten & Ausgaben** mit Kostenart (Grundsteuer, Wasser, Müll, Versicherung, Reparatur, Schuldzinsen …). Betriebskosten sind automatisch **umlagefähig**, Reparaturen, Zinsen und Verwaltung nicht. Verteilung nach Wohnfläche, Personen, Einheiten oder direkt.
- **📑 Nebenkostenabrechnung für den Mieter:** aus den umlagefähigen Kosten eines Jahres, anteilig nach Mietzeit, abzüglich Vorauszahlungen → Nachzahlung oder Guthaben, mit Betrag für haushaltsnahe Dienstleistungen (§ 35a). Druckbar als Brief/PDF. Gespeichert wird das Ergebnis mit Fälligkeit. Bis zum 31.12. des Folgejahres erinnert das Portal daran.
- **Erhaltene Nebenkostenabrechnung** (gemietetes Haus) erfassen: Nachzahlung als Frist, Einwände bis 12 Monate nach Erhalt, § 35a-Betrag für die Steuer.
- **Darlehen:** Sollzins, Rate, Restschuld laut Bank. Das Portal schätzt Restschuld heute, Zinsen und Tilgung im Jahr und die Restschuld am Ende der Zinsbindung. **Ein Jahr vor Ende der Zinsbindung** kommt die Erinnerung „Anschlussfinanzierung angehen“.
- **📊 Jahresübersicht für die Steuer (Anlage V):** Mieteinnahmen und Umlagen (aus den Mieteingängen, sonst laut Vertrag), Werbungskosten nach Gruppen, Abschreibung (AfA) aus Kaufpreis × Gebäudeanteil × Satz, Überschuss bzw. Verlust. Dazu Bruttomietrendite und Cashflow. Export als CSV für den Steuerberater. *Ohne Gewähr – keine Steuerberatung.*
- **Zählerstände** mit Verbrauch seit der letzten Ablesung und Foto vom Zähler.
- **Verträge und Termine** lassen sich einem Objekt zuordnen (z. B. Strom, Internet, Gebäudeversicherung, Schornsteinfeger) und erscheinen dann auf der Objektseite.
- **Startseite:** Mieteinnahmen zählen zu den Einnahmen, eigene Miete, Darlehensraten und laufende Hauskosten zu den Ausgaben. Wer Miete vorher als Vertrag „Wohnen & Miete“ oder Mieteinnahmen unter „Arbeit & Einkommen“ erfasst hat, bekommt einen Hinweis auf doppelte Zählung.
- **Lückencheck:** Bei eigenem Objekt ist die Wohngebäudeversicherung Grundschutz, bei Vermietung zusätzlich die Haus- und Grundbesitzerhaftpflicht.
- **Mail-Erinnerungen:** eigene Kategorie „Immobilien“ unter *Mein Konto*.

### KFZ
Jede Person kann **beliebig viele Fahrzeuge** haben (Auto, Motorrad, Wohnmobil, Anhänger, E-Bike …). Die **🚘 Übersicht** zeigt alle Fahrzeuge als Karten mit km-Stand, HU, Inspektion, Kosten und Verbrauch, dazu die anstehenden Fristen.
- **Fahrzeug:** Kennzeichen, FIN, Antrieb, Halter und Hauptfahrer, Kauf und geschätzter Wert (→ Wertverlust), Kfz-Steuer, Schadenfreiheitsklassen. Für den Notfall: Pannenhilfe, wo der Zweitschlüssel und der Fahrzeugbrief liegen. Dazu Fotos und Dokumente aus Paperless.
- **Fristen:** HU/AU, Inspektion **nach Datum oder km-Stand** und Garantieende. Bei km schätzt das Portal aus den bisherigen km-Ständen, wann der Stand erreicht ist (in der Liste mit „ca.“).
- **🔧 Werkstatt & Wartung** als digitales Scheckheft: Datum, km-Stand, Werkstatt, Arbeiten, Kosten, Rechnung aus Paperless. Nach einem **HU-Eintrag** setzt das Portal die nächste HU automatisch (Datum + HU-Intervall, meist 24 Monate). Nach einer **Inspektion** setzt es die nächste nach den Intervallen beim Fahrzeug (z. B. 12 Monate oder 30.000 km). Steht im Serviceheft etwas anderes, trägst du es im Werkstatt-Eintrag unter „Danach fällig“ ein.
- **⛽ Tankbuch:** km-Stand, Liter (bzw. kWh bei Elektroautos) und Betrag. Daraus ergeben sich der **Verbrauch von voll bis voll** und der Preis pro Liter. Über der Liste stehen **Gesamtkosten, Gesamtkilometer und Kosten pro km**. Sie richten sich nach dem Filter, z. B. für ein Fahrzeug oder ein Jahr. Bei den Kosten pro km zählt die erste Füllung nicht mit, weil sie noch zu den Kilometern davor gehört. Darunter zeigt die **Auswertung** je Fahrzeug Kosten, Kilometer und Menge je Monat und Jahr sowie den Verlauf von Verbrauch und Preis als Diagramm.
- **km-Stand:** Höhere Stände aus Tankbuch und Werkstatt übernimmt das Portal automatisch ins Fahrzeug. Ohne Tankbuch reicht ab und zu „km speichern“ auf der Fahrzeugkarte.
- **🛞 Reifen:** Sommer-, Winter- und Ganzjahresreifen mit Größe, DOT (Alter), Profiltiefe und Lagerort, z. B. Keller oder Reifenhotel. Das Portal erinnert im **Oktober** an Winterreifen und im **April** an Sommerreifen, je nachdem, welcher Satz montiert ist. Bei zu wenig Profil kommt eine Warnung (Empfehlung: Sommer ab 3 mm, Winter ab 4 mm erneuern).
- **Kosten:** Kfz-Versicherung, Leasing, Finanzierung und Schutzbrief sind normale **Verträge** mit „Gehört zu Fahrzeug“. Zusammen mit Kfz-Steuer, Werkstatt und Tanken (Ø der letzten 12 Monate) ergibt das die **Kosten pro Monat** und, mit der Fahrleistung, die **Kosten pro km**. Die Fahrzeugseite zeigt die laufenden Kosten zusätzlich je Jahr.
- **Warnung bei zu viel Fahrleistung:** Ist bei der Versicherung eine jährliche Fahrleistung eingetragen und fahrt ihr deutlich mehr, weist die Fahrzeugseite darauf hin.
- **Termine** (z. B. Klimaservice) und **Schadenfälle** (z. B. Steinschlag) lassen sich einem Fahrzeug zuordnen.
- **Startseite:** Kfz-Steuer, Werkstatt und Tanken zählen zu den Ausgaben. Die Verträge zählen dort ohnehin schon mit.
- **Lückencheck:** Fahrzeuge ohne verknüpfte Versicherung werden genannt (außer E-Bikes).
- **Mail-Erinnerungen:** eigene Kategorie „Fahrzeuge“ unter *Mein Konto*.
- **Löschen** eines Fahrzeugs nimmt Tankbuch, Werkstatt-Einträge und Reifen mit. Besser: Status „verkauft“. Dann bleibt die Historie erhalten, und das Portal erinnert an nichts mehr.

### Rechnungen
Für Rechnungen, die man aufheben muss: wegen der **Garantie** oder für die **Steuer**. Die Rechnung selbst liegt in Paperless und wird verknüpft. Alternativ geht ein Foto, z. B. vom Kassenbon.
- **🛡 Garantien:** Kaufdatum und Garantie in Monaten (gesetzliche Gewährleistung: 24) oder direkt „Garantie bis“, dazu Seriennummer und Hersteller. Das Portal erinnert vor Ablauf, damit Mängel noch rechtzeitig gemeldet werden. Rückgabe- bzw. Widerrufsfristen erscheinen ebenfalls. Status „Garantiefall läuft“ für Reparaturen, „erledigt / Gerät weg“ beendet die Erinnerung.
- **Für die Steuer** wählt man je Rechnung die Art:
  - **Werbungskosten** mit beruflichem Anteil, z. B. 50 % beim Laptop
  - **Krankheitskosten** abzüglich Erstattungen der Krankenkasse
  - **Haushaltsnahe Dienstleistungen** und **Handwerkerleistungen** (§ 35a) mit den Arbeitskosten ohne Material
  - **Spenden**, **Vorsorge**, **Sonstiges**

  Es zählt das Jahr der Zahlung, ein anderes Jahr lässt sich eintragen.
- **📊 Steuer (Jahresübersicht):**
  - Summen je Art
  - Werbungskosten je Person im Vergleich zum Arbeitnehmer-Pauschbetrag
  - mögliche Steuerermäßigung nach § 35a (20 %, höchstens 4.000 € bzw. 1.200 €), mit den §-35a-Beträgen aus dem Modul Immobilien
  - Hinweise auf fehlende Belege, fehlende Arbeitskosten und Barzahlungen

  Drucken bzw. PDF und CSV für den Steuerberater. Die Steuerwerte (Stand 2026) stehen oben in `app/rechnungen.py`. *Ohne Gewähr – keine Steuerberatung.*
- Rechnungen lassen sich einer **Person**, einem **Fahrzeug** oder einer **Immobilie** zuordnen und erscheinen dann auch dort.
- Tipp: Arzt- und Apothekenrechnungen auf **„nur für mich“** stellen. Der Knopf „+ Arzt / Apotheke“ macht das schon.
- **Mail-Erinnerungen:** eigene Kategorie „Rechnungen“ unter *Mein Konto*.

### Altersvorsorge
Jede Person hat mehrere **Vorsorge-Bausteine**: gesetzliche Rente, Zusatzversorgung im öffentlichen Dienst, Pension, Betriebsrente, Riester, Rürup, private Rentenversicherung, Lebensversicherung, Depot oder Sparplan.
- **Werte aus den Unterlagen übernehmen:** Stand vom, bisher erreichte Rente, Rente laut Hochrechnung, Guthaben heute, Kapital bei Auszahlung. Ist eine Standmitteilung älter als 15 Monate, erinnert das Portal daran.
- **Rentenbeginn:** Aus dem Geburtsdatum (unter *Haushaltsmitglieder*) berechnet das Portal die Regelaltersgrenze und den Rentenbeginn. Drei Monate vorher kommt die Frist **„Rente beantragen“**, bei anderen Bausteinen „Auszahlung vorbereiten“.
- **Beiträge:** Läuft ein Beitrag schon als Vertrag (Kategorie „Sparen & Altersvorsorge“), wird der Vertrag verknüpft und nur dort gezählt. Ein Sparplan ohne Vertrag bekommt einen eigenen Beitrag und zählt dann in der Übersicht als Ausgabe.
- **📈 Übersicht & Rentenlücke** je Person: Renten brutto, was aus Kapital monatlich drin ist (verteilt auf 25 Jahre), grob netto (−20 % für Kranken-/Pflegeversicherung und Steuer), dazu der Bedarf (80 % des heutigen Nettos aus „Arbeit & Einkommen“) und die **Rentenlücke**. Depots ohne Hochrechnung werden mit Guthaben, Beitrag und einer selbst gewählten Rendite hochgerechnet. Die Annahmen stehen oben in `app/altersvorsorge.py`. *Grobe Schätzung ohne Gewähr – keine Beratung.*
- **Notfallordner:** alle Bausteine mit Anbieter, Nummer und dem Feld „Im Todesfall“ (z. B. Hinterbliebenenrente beantragen, Bezugsberechtigte).
- **Mail-Erinnerungen:** eigene Kategorie „Altersvorsorge“ unter *Mein Konto*.
- **Rechte:** Wer „Arbeit & Einkommen“ sehen darf, bekommt beim Update dasselbe Recht für Altersvorsorge.

### Haushaltsbuch
Für alles, was nicht als Vertrag läuft: Einkaufen, Tanken, Essen gehen, Kleidung …
- **⬆ Umsätze importieren:** Im Online-Banking die Umsätze als **CSV** exportieren, im Portal das Konto wählen und hochladen. Das klappt auch mit Kreditkarte und PayPal. Das Portal erkennt die Spalten selbst und überspringt vorgemerkte Umsätze und fremde Währungen. Schon importierte Umsätze erkennt es wieder, überlappende Zeiträume sind also kein Problem. Jeder Import lässt sich mit **„Rückgängig“** komplett zurücknehmen. Die Datei selbst wird nicht gespeichert.
- **Von Hand:** „+ Ausgabe“ z. B. für Barzahlungen, auf Wunsch mit Foto vom Kassenbon (am Handy direkt aufnehmen).
- **🪄 Sortieren:** Gleiche Händler stehen zusammen. Einmal eine Kategorie wählen, mit **„immer so“** legt das Portal eine Regel an und sortiert solche Umsätze künftig selbst. Regeln lassen sich unter *Regeln fürs Sortieren* bearbeiten. Von Hand sortierte Umsätze ändern Regeln nie.
- **Verträge werden erkannt:** Steht die Vertrags- oder Kundennummer im Verwendungszweck, oder passt der Beitrag genau zu einem Vertrag desselben Anbieters, wird der Umsatz dem Vertrag zugeordnet. Er zählt dann bei den festen Ausgaben und nicht doppelt. Gehalt erkennt das Portal am Arbeitgeber aus „Arbeit & Einkommen“.
- **Umbuchungen** zwischen eigenen Konten (z. B. Kreditkartenabrechnung, PayPal-Aufladung) zählen nicht. PayPal-Aufladungen erkennt das Portal selbst. Den PayPal-Umsatz auf dem Girokonto einmal als „Umbuchung“ sortieren und „immer so“ wählen.
- **🎯 Budgets** pro Kategorie und Monat. Die Übersicht zeigt eine Ampel: gelb ab 80 %, rot darüber.
- **📊 Monatsübersicht:** Ausgaben nach Kategorie mit Vormonat und Budget, Verlauf der letzten sechs Monate und wohin das meiste Geld ging.
- **Startseite:** Unter „Einnahmen und Ausgaben“ steht zusätzlich der **Ø der variablen Ausgaben** der letzten drei vollen Monate und was danach **wirklich übrig bleibt**.
- **Sehr viele Umsätze:** Die Liste zeigt die neuesten 300, ältere findest du über Suche und Filter.

### Notfallordner
- **📕 Notfallordner:** eine Seite mit allem, was der Partner im Ernstfall braucht, zum **Drucken oder als PDF**:
  1. Ansprechpartner und Hinweise
  2. Personen mit Arbeitgeber und Konten
  3. Konten und Karten
  4. Versicherungen mit Vertragsnummer und Schaden-Hotline
  5. weitere Verträge mit Kündigungstermin
  6. Haus und Immobilien: Haupthahn, Sicherungskasten, Notdienste, Mieter bzw. Vermieter, Darlehen
  7. Fahrzeuge: Kennzeichen, FIN, Halter, Versicherung mit Schaden-Hotline, Pannenhilfe, Zweitschlüssel und Fahrzeugbrief
  8. Altersvorsorge: Anbieter, Nummer, was im Todesfall zu tun ist
  9. was gerade ansteht
- **Notfall-Infos** für alles, was sonst nirgends steht: Hausarzt, Testament und Vorsorgevollmacht (wo liegen sie?), Patientenverfügung, Notar, Ersatzschlüssel …
- Die IBAN ist standardmäßig gekürzt. Vollständig nur auf Wunsch, mit Eintrag im Protokoll. Beiträge lassen sich ausblenden.
- **Einmal im Jahr prüfen:** Das Portal erinnert im Kalender und auf Wunsch per Mail (*Mein Konto → Notfallordner*). Mit *Geprüft und neu gedruckt* beginnt das Jahr von vorn, für den ganzen Haushalt. Die erste Erinnerung kommt 30 Tage nach dem Update.
- **Passwörter stehen nicht im Notfallordner.** Tipp: In Bitwarden den **Notfallzugriff** für den Partner einrichten und als Notfall-Info vermerken.
- Hinweis: Jeder sieht nur, was er auch sonst sieht. Was im Ernstfall wichtig ist, gehört daher auf „gemeinsam“. Alternativ den eigenen Ausdruck hinterlegen.

### Termine & Erinnerungen
- Für alles ohne Vertrag: Ausweis läuft ab, Schornsteinfeger, Steuererklärung, Reifenwechsel …
- **Wiederkehrend:** z. B. *alle 12 Monate*. Mit **„✓ Erledigt“** springt der Termin automatisch auf das nächste Datum.
- Ein Termin kann zu einem Vertrag, einer Person, einer Immobilie oder einem Fahrzeug gehören.

### Papierkorb
Gelöschte Einträge liegen 30 Tage unter **🗑 Papierkorb**, mit Fotos, verknüpften Dokumenten und allem, was dazugehört (z. B. Tankbuch). Mit *Wiederherstellen* ist alles wieder da. Private Einträge sieht dort nur der Besitzer. Einzeln gelöschte Fotos und rückgängig gemachte Importe landen nicht im Papierkorb.

### Gleichzeitig bearbeiten
Ändern zwei Personen denselben Eintrag, warnt das Portal beim Speichern und zeigt, was sich unterscheidet. Es überschreibt nichts ohne Rückfrage.

### „gemeinsam“ oder „nur für mich“
Jeder Vertrag und jeder Termin ist entweder **gemeinsam** (beide sehen ihn) oder **nur für mich**.
- „Nur für mich“ sieht **ausschließlich**, wer den Eintrag angelegt hat. Das gilt auch für Administratoren und überall: Listen, Übersicht, Kosten, Suche, Kalender-Abo, Mails, CSV-Export.
- Im **Protokoll** steht bei privaten Einträgen anderer nur, dass etwas geändert wurde – ohne Namen und Werte.
- Wer einen bestehenden Eintrag auf „nur für mich“ **umstellt**, wird sein Besitzer, auch wenn ihn jemand anderes angelegt hat.
- Unter **Benutzer & Rechte** zeigt das Portal, wie viele private Einträge jeder Benutzer hat (nur die Anzahl). Private Einträge **ohne Besitzer** (z. B. von einem gelöschten Benutzer) sieht niemand. Sie lassen sich dort mit einem Klick wieder auf „gemeinsam“ stellen. Ein neu angelegter Benutzer übernimmt nie Einträge oder den Kalender-Link eines gelöschten.
- Ausnahme: Das **Komplett-Backup** (nur Admin) enthält die ganze Datenbank, also auch private Einträge.

### Übersicht
**Jeder sieht zuerst seine eigenen Zahlen** („👤 Meine Zahlen“): eigenes Einkommen gegen die eigenen festen Ausgaben. Die **Haushaltsausgaben** erscheinen nur auf Wunsch über den Umschalter **„🏠 Haushalt“**. Dort stehen alle Einnahmen und Ausgaben, dazu eine Aufteilung je Person und eine Zeile „gemeinsam“. Die gewählte Ansicht merkt sich das Portal für jeden Benutzer.

Wem ein Betrag gehört:
- **Einkommen:** der eingetragenen Person.
- **Verträge:** dem Vertragsinhaber. Ist keiner eingetragen, zählt das Abbuchungskonto, danach der Halter des Fahrzeugs bzw. der Eigentümer der Immobilie.
- **Kontoführung:** dem Kontoinhaber.
- **Miete, Darlehen und Hauskosten:** dem Eigentümer bzw. Mieter der Immobilie, sonst dem Konto.
- **Fahrzeuge:** dem Halter.
- Was zu einem **Gemeinschaftskonto** gehört oder keiner Person zugeordnet ist, zählt als **gemeinsame Haushaltsausgabe**.
- Eigene Einträge „nur für mich“ ohne Person zählen zu einem selbst.

Damit das funktioniert, muss jedem Benutzer unter **Benutzer & Rechte** seine Person zugeordnet sein. Sonst zeigt die Übersicht die Zahlen des ganzen Haushalts.

Fixkosten pro Monat und Jahr, Kosten nach Kategorie, die teuersten Verträge, alle Fristen der nächsten 60 Tage (`WARN_DAYS`) und Hinweise auf unvollständige Verträge, z. B. ohne Beginn, ohne Beitrag oder ohne Dokument.

## Fristen im iPhone-Kalender (iCloud)

Unter **🗓 Fristenkalender** hat jeder Benutzer einen **persönlichen Abo-Link**. Er enthält alle Fristen, die dieser Benutzer sieht, mit seinen eigenen privaten Einträgen und mit Erinnerung 7 Tage vorher.

- **iPhone:** *Einstellungen → Apps → Kalender → Kalenderaccounts → Account hinzufügen → Andere → Kalenderabo hinzufügen* → Link einfügen.
- **Mac:** Kalender → *Ablage → Neues Kalenderabonnement …* → Ort **„Auf meinem Mac“**.

> **Wichtig:** Wählst du am Mac als Ort „iCloud“, ruft **Apple** den Link ab statt deines Geräts. Dann müsste das Portal aus dem Internet erreichbar sein. Abonnierst du direkt auf jedem Gerät, reicht das Heimnetz bzw. ein VPN.
>
> Der Link enthält einen geheimen Schlüssel. Wer ihn hat, sieht Termine und Vertragsnamen, aber keine Kosten. Mit *Neuen Link erzeugen* bekommst du einen neuen, der alte gilt dann nicht mehr. Neue Links für alle: Datei `ics.token` im Volume löschen und Container neu starten.

## Als App auf dem Handy
- **iPhone:** Portal in Safari öffnen → *Teilen → Zum Home-Bildschirm*. Es startet dann mit eigenem Symbol und ohne Browserleiste.
- **Android:** in Chrome *⋮ → Zum Startbildschirm hinzufügen*.

## E-Mail-Erinnerungen

1. **Admin:** *📧 E-Mail-Versand* → Mailserver eintragen, z. B. ein eigenes Postfach `portal@…`. Dazu die **Adresse des Portals** für die Links in den Mails, dann *Testmail senden*.
2. **Jeder Benutzer:** *Mein Konto → E-Mail-Benachrichtigungen* → Adresse eintragen und wählen:
   - *Verträge: letzter Kündigungstag und Vertragsende*
   - *Termine & Erinnerungen*
   - Erste Erinnerung 7 bis 90 Tage vorher.
3. Das Portal prüft einmal täglich (Standard 07:00, auf Wunsch nur werktags). Pro Person kommt höchstens **eine Sammel-Mail** am Tag. Jede Frist wird nur dreimal gemeldet: zur ersten Erinnerung, 7 Tage vorher und am Fälligkeitstag. Ist der Mailserver nicht erreichbar, versucht es das Portal jede Stunde neu und zeigt einen Hinweis auf der Startseite.

„Passwort vergessen?“ auf der Anmeldeseite funktioniert, sobald der Mailversand eingerichtet ist. Die 2FA bleibt dabei aktiv.

## Paperless-ngx

**Admin:** *📎 Paperless* öffnen und eintragen:
1. **Adresse für das Portal**, z. B. `http://paperless:8000`, wenn beide Container im selben Docker-Netz laufen.
2. **Adresse im Browser** für die Links, z. B. `https://paperless.example.com`.
3. **API-Token**: in Paperless oben rechts auf den Benutzernamen, dann *Mein Profil → API-Auth-Token*. Er wird verschlüsselt gespeichert.

Mit *Verbindung testen* prüfst du das gleich. Die Einstellungen gelten für **alle Benutzer** und sofort, ohne Neustart.

Alternativ in der Datei `.env`. Was im Portal eingetragen ist, hat Vorrang:
```bash
PAPERLESS_URL=http://paperless:8000               # vom Container aus erreichbar
PAPERLESS_PUBLIC_URL=https://paperless.example.com # für Links im Browser
PAPERLESS_TOKEN=…                                  # Paperless → Profil → API-Token
```
Auf jeder Vertrags- und Terminseite gibt es dann **„In Paperless suchen“**. Vorbelegt ist die Vertragsnummer. *Verknüpfen* hängt das Dokument an, mit Vorschaubild und PDF-Anzeige. Das Dokument bleibt in Paperless. Ohne Token lassen sich Dokumente auch per ID verknüpfen.

**Private Dokumente:** Wer Einträge bearbeiten darf, findet über die Suche alle Dokumente, die der Paperless-Benutzer des Tokens sieht. Dokumente, die nur an Einträgen hängen, die er nicht sehen darf (z. B. „nur für mich“), blendet das Portal aus. Noch nicht verknüpfte Dokumente kann es nicht als privat erkennen. Also gleich mit einem privaten Eintrag verknüpfen oder in Paperless für den Benutzer des Tokens sperren.

## Installation

Du brauchst einen Rechner oder Server mit **Docker** und **Docker Compose** (z. B. Linux-Server, NAS, Raspberry Pi).

### Variante A: selbst bauen (Standard)
```bash
git clone https://github.com/<dein-github-name>/PAPERSbutSMART.git
cd PAPERSbutSMART
cp .env.example .env
```
In der Datei `.env` die eigenen Einstellungen eintragen (alles ist dort erklärt). Wichtig ist nur `ADMIN_PASSWORD` – oder leer lassen, dann erzeugt das Portal beim ersten Start ein Passwort. Danach:
```bash
docker compose up -d --build
```
Das Passwort steht dann im Protokoll:
```bash
docker compose logs papersbutsmart
```

### Variante B: fertiges Image
Wird eine neue Version veröffentlicht (Tag wie `v1.11.1`), baut GitHub automatisch ein fertiges Image für PC/Server (amd64) und Raspberry Pi/NAS (arm64): `ghcr.io/<dein-github-name>/papersbutsmart`. Dann in `.env` eintragen:
```bash
IMAGE=ghcr.io/<dein-github-name>/papersbutsmart:latest
```
und statt zu bauen
```bash
docker compose pull && docker compose up -d
```

### Erste Schritte
Danach `http://<server>:8080` öffnen:
1. Mit `admin` anmelden, Passwort unter *Mein Konto* ändern und 2FA einrichten.
2. Unter **Haushaltsmitglieder** euch beide anlegen.
3. Unter **Benutzer & Rechte** einen zweiten Benutzer für deine Partnerin bzw. deinen Partner anlegen, Vorlage *„Partner/in – alles pflegen“*. Kein Administrator nötig.
4. Verträge erfassen. Tipp: Bei vielen Verträgen erst eine Excel-Liste machen und unter *Verträge → ⬆ Import* einlesen (Vorlage dort zum Download).

### Update
Selbst gebaut: `git pull && docker compose up -d --build` · fertiges Image: `docker compose pull && docker compose up -d`.
Neue Felder werden beim Start automatisch in der Datenbank ergänzt, vorher sichert das Portal den alten Stand. Eigene Einstellungen stehen in `.env` und bleiben beim Update unberührt.

> **Update von 1.11.0 oder älter:** Früher standen die Einstellungen direkt in `docker-compose.yml`. Wer dort etwas geändert hat (z. B. `BEHIND_PROXY`, Paperless), überträgt diese Werte einmal in die neue Datei `.env` und setzt `docker-compose.yml` zurück: `git checkout docker-compose.yml`, dann `git pull`.

> Früher hieß die Software „Haushaltsportal“. Beim ersten Update nach der Umbenennung einmal `docker compose up -d --build --remove-orphans` ausführen, damit der alte Container entfernt wird.

#### Update auf 1.12.0: neuer Name des Datenspeichers
Bis Version 1.11.x hieß der Datenspeicher (Docker-Volume) fest `haushaltsportal_data`. Jetzt heißt er `papersbutsmart_data` und lässt sich in `.env` über `DATA_VOLUME` einstellen.

**Wichtig – vor dem Update entscheiden**, sonst startet das Portal nach dem Update leer (die Daten sind dann nicht weg, nur im alten Datenspeicher):

**Weg 1 – alten Namen behalten (am schnellsten):** In `.env` eintragen
```bash
DATA_VOLUME=haushaltsportal_data
```
und wie gewohnt updaten. Fertig.

**Weg 2 – in den neuen Datenspeicher umziehen:**
1. Zur Sicherheit im Portal *💾 Backup → Komplett-Backup herunterladen*.
2. Portal stoppen und die neue Version holen:
   ```bash
   docker compose down
   ```
   ```bash
   git pull
   ```
3. Alles 1:1 in den neuen Datenspeicher kopieren:
   ```bash
   docker run --rm -v haushaltsportal_data:/alt -v papersbutsmart_data:/neu alpine sh -c "cp -a /alt/. /neu/"
   ```
4. Starten und prüfen, ob alles da ist:
   ```bash
   docker compose up -d --build
   ```
5. Den alten Datenspeicher noch ein paar Wochen **behalten**. Erst wenn sicher alles stimmt, löschen:
   ```bash
   docker volume rm haushaltsportal_data
   ```

Statt Schritt 3 geht auch: das Portal mit dem leeren neuen Datenspeicher starten, mit dem neuen Admin-Zugang anmelden (Passwort steht in `docker compose logs papersbutsmart`) und unter *💾 Backup → Backup wiederherstellen* die ZIP aus Schritt 1 hochladen.

### Backup & Wiederherstellen
**Automatisch:** Jeden Tag (Standard 03:00 Uhr) legt das Portal ein Komplett-Backup an und prüft es. War der Server zu der Zeit aus, holt es das nach. Es bleiben die letzten 14 Backups und der erste Stand jedes Monats (6 Monate lang). Uhrzeit und Anzahl stehen unter *💾 Backup*. Klappt es nicht, erscheint beim Administrator ein Hinweis auf der Startseite, und das Portal versucht es jede Stunde neu.

**Vor jedem Update:** Startet eine neue Version, hebt das Portal zuerst den Stand von vorher auf. Er erscheint kurz danach unter *💾 Backup* mit dem Zusatz „vor dem Update“, auch wenn das tägliche Backup ausgeschaltet ist.

> **Wichtig – Backups auf ein anderes Laufwerk legen.** Ohne Angabe landen sie in einem eigenen Docker-Volume auf derselben Festplatte. Das hilft bei Fehlern, aber nicht bei einem Festplattendefekt. Besser: einen Ordner auf einem anderen Laufwerk anlegen und in `.env` eintragen:
> ```bash
> mkdir -p /pfad/zum/ordner && chown 1000:1000 /pfad/zum/ordner
> ```
> ```bash
> BACKUP_ZIEL=/pfad/zum/ordner
> ```
> Danach `docker compose up -d`. Die Dateien enthalten den Schlüssel und alle privaten Einträge. Der Ordner sollte nur für dich zugänglich sein.

**Von Hand:**
- *💾 Backup → Komplett-Backup herunterladen* (nur Admin) erstellt eine ZIP-Datei mit allen Daten, Fotos, Logo und dem Schlüssel.
- *💾 Backup → Backup wiederherstellen* spielt so eine ZIP-Datei wieder ein – auch für einen Umzug auf einen neuen Server. Dabei werden **alle jetzigen Daten ersetzt**. Zur Sicherheit muss man das Wort `WIEDERHERSTELLEN` eintippen.
- Vorher prüft das Portal die Datei (vollständig, unbeschädigt, Schlüssel passt, mindestens ein Administrator) und legt den bisherigen Stand als **automatische Sicherung** ab. Die letzten drei stehen auf der Backup-Seite zum Herunterladen.
- Danach meldet sich jeder mit dem Zugang aus dem Backup neu an.
- Hinter einem Reverse-Proxy muss dieser große Uploads erlauben (z. B. Nginx: `client_max_body_size 4g;`).
- Ohne Portal geht es auch von Hand – die Anleitung steht als `LIESMICH.txt` in jeder Backup-ZIP.

### Sicherheit (bitte lesen)
Im Portal stehen Vertragsdaten und Kosten. Empfehlung:
- **Nicht offen ins Internet stellen.** Am besten nur im Heimnetz bzw. über ein VPN nutzen oder hinter einer zentralen Anmeldung (SSO) mit 2FA.
- `REQUIRE_2FA=1` (ist voreingestellt).
- Hinter dem Reverse-Proxy in `.env`: `TRUSTED_PROXY=<ip-des-proxys>`. Nur er darf dann die echte Adresse des Besuchers weitergeben. `COOKIE_SECURE=1` dazu, sobald das Portal nur noch über HTTPS aufgerufen wird. Das ältere `BEHIND_PROXY=1` geht weiter, vertraut aber jedem Absender.
- **Backup:** Das Volume `papersbutsmart_data` (bzw. den Namen aus `DATA_VOLUME`) mit eurer Backup-Lösung sichern, zusätzlich ab und zu *💾 Backup → Komplett-Backup*. Die ZIP-Datei enthält den Schlüssel, also sicher aufbewahren.

### Branding
- Logo: Chip mit Glühbirne, Schriftzug in Weiß/Orange. Vorlage als SVG: `app/static/branding/logo.svg`.
- Farben über `BRAND_PRIMARY`/`BRAND_ACCENT`. Standard ist Orange `#F28C28` auf Navy `#1F3A5F`.
- Eigenes Logo, Favicon oder Hintergrund: `logo.png`, `favicon.png`, `background.jpg` ins Volume unter `/data/branding/` legen. Sie ersetzen die mitgelieferten Dateien ohne Neubau.
  ```bash
  docker cp logo.png papersbutsmart:/data/branding/logo.png
  ```

## Weitere Funktionen
- **Zwei-Faktor-Anmeldung** mit jeder Authenticator-App und 10 Wiederherstellungscodes. Zum Einrichten ist das Passwort nötig, auch für ein neues Handy (*Mein Konto → Neues Handy einrichten*). Ist das alte Handy weg, hilft ein Wiederherstellungscode oder der Administrator unter *Benutzer & Rechte*.
- **Rechte pro Modul:** *kein Zugriff*, *lesen* oder *bearbeiten*, dazu Administrator. Summen aus Bereichen ohne Recht (z. B. das Gehalt beim Konto) erscheinen nicht. Nur der **Name** eines verknüpften Eintrags bleibt lesbar, z. B. das Konto bei einem Vertrag. Ganz verbergen lässt er sich mit „nur für mich“.
- **Module ein/aus** unter *🧩 Module*. Die Daten bleiben dabei erhalten.
- **Protokoll** jeder Änderung, Anmeldung und jedes Exports.
- **CSV-Export/-Import** für Excel.
- Sperre nach Fehlversuchen. Ändert jemand sein Passwort, werden alle anderen Geräte abgemeldet.
- Heller und dunkler Modus, Bedienung am Handy über **☰ Menü**.

## Entwicklung
Siehe `CLAUDE.md`. Vor jedem Push `python tests/smoke_test.py` und `python tests/datenschutz_check.py` ausführen. Beide laufen auch automatisch bei jedem Pull Request, dazu ein Probebau des Docker-Images.

## Sicherheitslücken melden
Siehe [`SECURITY.md`](SECURITY.md).

## Lizenz
MIT-Lizenz: Nutzen, ändern und weitergeben ist erlaubt, ohne Gewähr. Der Text steht in [`LICENSE`](LICENSE).
Die Liniensymbole stammen von Lucide (ISC-Lizenz, Text in `app/static/LIZENZ-symbole.txt`).

## Systeminformationen und Belege ab 1.16

**Verwaltung → Systeminformationen** zeigt Administratoren die Portalversion, Datenbankgröße inklusive
Schreibprotokoll, freien Speicher am Daten- und Backup-Ziel sowie den letzten erfolgreichen automatischen
Sicherungslauf. Die Anzeige sagt nichts über externe Sicherungen oder deren Wiederherstellbarkeit aus.

**Verwaltung → Paperless → Dokumenteneingang** zeigt Administratoren die noch nicht zugeordneten Dokumente.
Blättere bei Bedarf weiter. Pro Seite prüft das Portal 20 Dokumente und überspringt auch Belege im Papierkorb.
Es sucht im Titel, beim Korrespondenten und im erkannten Text nach Anbieter, Kunden- und Vertragsnummer
(einschließlich Policennummer, jeweils ab vier Zeichen). Erst ein Klick bestätigt die Zuordnung.

Mit **Rechnung vorbereiten** öffnest du das normale Rechnungsformular. Prüfe Titel, Aussteller und Datum.
Fehlt im erkannten Text das Rechnungsdatum, schlägt das Portal das Dokumentdatum vor. Der Betrag wird nur
bei einer eindeutigen beschrifteten Summe vorgeschlagen, etwa „Gesamtbetrag 123,45 €“. Die Rechnung ist
zunächst auf „nur für mich“ gestellt. Beim Speichern wird der Beleg verknüpft.

**Direkt hochladen** geht mit Bearbeitungsrecht im Abschnitt „Belege aus Paperless“. Dafür benötigt der
Paperless-Benutzer des Tokens zusätzlich Rechte zum Hinzufügen von Dokumenten und zum Lesen der Aufgaben.
Der Verbindungstest prüft den Lesezugriff auf die Dokumentenliste. PDF, JPEG und PNG bis 15 MiB sind möglich,
Bilder bis 25 Megapixel werden als JPEG übertragen. Die Kameraauswahl hängt vom Browser ab.
Lass die Seite während der Verarbeitung offen. Nach etwa 90 Sekunden kannst du die Prüfung durch Neuladen
fortsetzen. Die Zuordnung läuft nur in dieser Browsersitzung. Bei Abbruch bleibt die Datei in Paperless.
Bei Duplikaten, Verbindungsfehlern oder nach Abmeldung zuerst dort nachsehen und gegebenenfalls manuell verknüpfen.
Das Portal warnt bei fehlenden Belegen beim Laden der Vorschau. „Verfügbarkeit prüfen“ fragt direkt nach.

**Datenschutz** – Die Sichtbarkeit im Portal ändert keine Berechtigungen in Paperless. Zwischen Upload und
Verknüpfung kann der Beleg über die gemeinsame Paperless-Suche sichtbar sein. Für vertrauliche Dokumente
vorher die Freigaben in Paperless prüfen. Die Vorschläge werden lokal aus den Paperless-Daten ermittelt.
