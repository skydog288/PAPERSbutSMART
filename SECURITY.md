# Sicherheitslücken melden

PAPERSbutSMART verwaltet sehr persönliche Daten (Verträge, Konten, Einkommen). Wenn du eine Sicherheitslücke findest,
melde sie bitte **nicht** als öffentliches Issue.

So geht's: Im Repository auf **Security → Report a vulnerability** klicken („private Meldung“). Die Meldung sieht dann
nur der Betreiber des Projekts.

Hilfreich sind:
- was man tun muss, um die Lücke auszunutzen (Schritte),
- welche Version betroffen ist (steht unten in der Seitenleiste des Portals),
- was dadurch passieren kann.

## Hinweise für den Betrieb

- Das Portal nicht offen ins Internet stellen – am besten nur im Heimnetz, per VPN oder hinter einer zentralen
  Anmeldung (SSO) mit 2FA.
- Zwei-Faktor-Anmeldung eingeschaltet lassen (`REQUIRE_2FA=1`).
- Hinter einem Reverse-Proxy mit HTTPS `TRUSTED_PROXY=<ip-des-proxys>` und `COOKIE_SECURE=1` setzen.
- Regelmäßig aktualisieren (siehe README, „Update“).
