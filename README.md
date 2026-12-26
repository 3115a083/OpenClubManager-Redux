# OpenClubManager Redux

**Self-hosted Vereinsverwaltung mit Fokus auf einfache, manuelle Finanzen.**

OpenClubManager Redux is a self-hosted club-management application with a manual cash journal, membership dues, document storage and optional integrations. It is an independent AGPL-licensed continuation of [OpenClubManager](https://github.com/AnSieger/OpenClubManager), based on upstream commit `14b1493041c42a48a70af70da8aa30fca9bb3eba`.

**Version 0.1.2-beta.** The `latest` image aliases track the most recent successfully tested beta from `main`. PostgreSQL and Caddy remain pinned by digest. To pin Redux itself, set `REDUX_IMAGE=ghcr.io/3115a083/openclubmanager-redux:0.1.2-beta` and (if used) `REDUX_MCP_IMAGE=ghcr.io/3115a083/openclubmanager-redux-mcp:0.1.2-beta` in the stack environment. Test with synthetic data before using real club data. A successful CI run and an independent review are required before production use.

## Funktionen

| Bereich | Umfang |
|---|---|
| Mitglieder | Stammdaten, Import und Export, Gruppen, Familien, Rollen, eigene Textfelder, mehrere Vereine |
| Beiträge | Jahresbeitrag als Standard, monatliche/quartalsweise/halbjährliche Intervalle, individuelle Tarife, Ermäßigungen und Befreiungen, Vorschau, Teilzahlungen, Zahlungserinnerung via SMTP |
| Finanzen | Manuelle Einnahmen, Ausgaben, Beitragszahlungen, Rückerstattungen, Anfangsbestände, Umbuchungen, Storno, Kassenbuch, Kategorien, Soll-Ist-Ausgabenbudgets, Projekt-/Veranstaltungssalden, Auslagen, wiederkehrende Ausgaben |
| Dokumente | Lokale PDF-, PNG- und JPEG-Belege, Zugriff nach Rolle, Finanzbelegverknüpfungen, optionale Übergabe an Paperless-ngx |
| Organisation | Termine, Aufgaben, Dienstpläne, Protokolle, Beschlüsse, Inventar und Leihgaben, iCal-Dateiexport |
| Berichte | Jahresbericht als PDF mit Vereinslogo und CSV, manuelle und automatische PDF-Archivierung, Abschluss vergangener Buchungsjahre |
| Anmeldung | Erstlogin mit verpflichtendem Zugangsdatenwechsel, TOTP-Authenticator, Passkeys und optional GitHub OAuth / OpenID Connect |
| Komfort | Persönliche Dashboard-Auswahl, Deutsch und Englisch |
| Integration | REST-API, signierte Webhooks für n8n, privater Telegram-Bot, optionaler MCP-Server. Externe Schreibvorschläge brauchen eine Bestätigung in der Web-App. |

Keine Bankanbindung oder automatische Abbuchung erforderlich. Mitgliedsanträge, Mitgliedsausweise und Mitgliederportal gehören nicht zum Redux-Workflow. Die übernommenen Legacy-Bank- und Portal-Routen sind standardmäßig deaktiviert. Alte Upstream-Werkzeuge und Datenmodelle bleiben aus Gründen der Herkunft und Regressionstests im Quellcode, sind aber **keine unterstützte Redux-Installationsmethode**.

Redux ist ein vereinfachtes Einnahmen-/Ausgabenjournal (keine doppelte Buchführung), keine zertifizierte Buchhaltungs-, Steuer- oder GoBD-Lösung. EÜR und steuerlich gültige Spendenbescheinigungen sind nicht Bestandteil dieser Beta. Die PDF-Berichte nutzen feste Vorlagen mit Vereinslogo, keinen freien Vorlageneditor.

## Installation: Docker Compose / TrueNAS SCALE / Dockge

Voraussetzungen: Docker Compose mit Unterstützung für `configs.content`, HTTPS-Reverse-Proxy (z. B. Pangolin/Newt), vorhandenes externes Docker-Netz `newt` und eine eigene Subdomain. Die veröffentlichten Images sind für Linux amd64 vorgesehen. Ein Image ist erst nach erfolgreichem Publish-Workflow tatsächlich abrufbar.

1. [compose.yaml](compose.yaml) als neuen Dockge-Stack übernehmen.
2. [.env.example](.env.example) als private `.env` übernehmen. `CLUB_DOMAIN` ohne Protokoll und Pfad setzen. Drei unabhängige Zufallswerte erstellen:

   ```bash
   openssl rand -hex 32  # DB_BOOTSTRAP_PASSWORD
   openssl rand -hex 32  # REDUX_DB_PASSWORD
   openssl rand -hex 48  # DJANGO_SECRET_KEY
   ```

   Niemals die echten Werte ins Repository kopieren. `.env` nur für den Betreiber lesbar halten.
3. Das Docker-Netzwerk `newt` **nur falls noch nicht vorhanden** anlegen: `docker network create newt`.
4. Images beziehen und Stack starten:

   ```bash
   docker compose pull
   docker compose up -d --wait
   docker compose ps
   ```

5. Pangolin-Ressource einrichten: HTTPS-Domain wie `CLUB_DOMAIN`; Ziel `http://openclubmanager-redux-proxy-1:8080` über das gemeinsame Netzwerk `newt`. Host-Header der Domain beibehalten. Kein veröffentlichter Host-Port für Datenbank oder App. HTTPS endet am vorgeschalteten Proxy; das interne Docker-Netz gilt als vertrauenswürdig.
6. **Erstlogin nur in einem privaten, zugriffsbeschränkten Netz durchführen.** Bei einer leeren Datenbank erstellt Redux einmalig den Zugang `admin` / `admin`. Vor allen Vereinsfunktionen müssen Benutzername, Passwort (mindestens 12 Zeichen), E-Mail-Adresse und Vereinsname festgelegt werden. Danach unter „Mein Konto“ TOTP oder einen Passkey einrichten. Erst nach Einrichtung der MFA die öffentliche Pangolin-Ressource freigeben. Andere Sitzungen mit dem Standardpasswort werden ungültig. Bestehende Konten und Vereine werden nie überschrieben.

   **Sicherere Alternative für öffentlich erreichbare Erstinstallationen:** Vor dem allerersten Start `REDUX_BOOTSTRAP_ADMIN=0` in `.env` setzen. Dann wie bisher den einmaligen Setup-Link über die Serverkonsole erzeugen:

   ```bash
   docker compose exec app python manage.py prepare_installation \
     --email admin@example.org --club "Mein Verein" --name "Administration"
   ```

   Den Link privat öffnen und anschließend MFA einrichten. Die Einstellung wirkt nur vor dem Erstellen des Standardkontos; sie löscht keine existierenden Konten. Einladungen richten sich an Verwaltungsnutzer, nicht an normale Vereinsmitglieder.

### Anmeldung und Mehrfaktor-Authentifizierung

- **TOTP:** In „Mein Konto“ das aktuelle Passwort eingeben, QR-Code mit einer Authenticator-App scannen und den sechsstelligen Code bestätigen. Bei künftigen Passwort- oder OAuth-Anmeldungen ist ein frischer Code erforderlich.
- **Passkeys:** Unter „Mein Konto“ einen Passkey oder FIDO2-Sicherheitsschlüssel registrieren. Die App benötigt HTTPS und eine stabile Domain. Passkey-Anmeldung ist eigenständig und passwortlos. Ist ausschließlich ein Passkey eingerichtet, bleibt dieser der Anmeldeweg; für Passwort- oder OAuth-Anmeldung zusätzlich TOTP einrichten. Für Verwaltungsrollen setzt die OAuth-Verknüpfung und -Anmeldung eine aktive Authenticator-App voraus.
- Verwaltungsrollen müssen in Produktion einen lokalen Sicherheitsfaktor eingerichtet haben. Bei Verlust aller Faktoren muss der Serverbetreiber nach Identitätsprüfung `docker compose exec app python manage.py reset_mfa --email NAME_ODER_EMAIL` ausführen. Dies entfernt TOTP und Passkeys und beendet bestehende Sitzungen. Danach MFA erneut einrichten.

### Optional: GitHub OAuth oder eigener OpenID-Connect-Anbieter

Externe Anmeldung ist standardmäßig deaktiviert. Verwende ausdrücklich vertrauenswürdige Anbieter. OAuth legt keine Konten an und ordnet sie nicht anhand einer E-Mail-Adresse oder externer Rollen zu. Die Vereinsberechtigungen bleiben ausschließlich lokal. Anbieter-Zugangstokens werden nicht gespeichert.

**GitHub:** In GitHub unter Settings → Developer settings → OAuth Apps eine OAuth-App erstellen. Homepage URL `https://DEINE.DOMAIN`, Authorization callback URL `https://DEINE.DOMAIN/anmelden/oauth/github/callback/`. Client-ID und Client-Secret in der privaten `.env` eintragen:

```dotenv
REDUX_GITHUB_CLIENT_ID=
REDUX_GITHUB_CLIENT_SECRET=
```

**Self-hosted (OpenID Connect, z. B. Authentik oder Keycloak):** Einen vertraulichen Client mit Authorization Code Flow, S256-PKCE, Redirect-URI `https://DEINE.DOMAIN/anmelden/oauth/oidc/callback/` und dem Scope `openid` konfigurieren. Der Anbieter muss HTTPS, Discovery unter `/.well-known/openid-configuration`, signierte ID-Tokens und einen HTTPS-JWKS-Endpunkt bereitstellen. Issuer einschließlich ggf. abschließendem Slash exakt übernehmen:

```dotenv
REDUX_OIDC_ISSUER=https://sso.example.org/realms/verein
REDUX_OIDC_CLIENT_ID=
REDUX_OIDC_CLIENT_SECRET=
REDUX_OIDC_TOKEN_AUTH_METHOD=client_secret_basic
```

Falls der Anbieter Client-Authentifizierung im POST-Body voraussetzt, `client_secret_post` statt `client_secret_basic` setzen. Die App muss Discovery, Token- und JWKS-Endpunkte direkt über HTTPS erreichen können; HTTP-Weiterleitungen werden nicht unterstützt. Der Authorization-Endpunkt muss denselben HTTPS-Origin wie der Issuer verwenden. Beide Provider können parallel aktiviert werden. Nach Anpassung `docker compose up -d` ausführen. „Mein Konto“ öffnen, den gewünschten Provider verbinden und die lokale Passwort-/MFA-Bestätigung durchführen. Erst danach funktioniert der entsprechende Login-Button. Das Entfernen der Verknüpfung widerruft auch Sitzungen, die über diese Identität begonnen wurden. Die OAuth-Kontoanmeldung ist unabhängig vom statischen MCP-Bearer-Token.

Die PostgreSQL-Daten und lokalen Belege liegen in getrennten Docker-Volumes. Redux läuft als UID/GID 10001, nicht als Root. Named Volumes vermeiden die üblichen TrueNAS-ACL-Probleme. Wer Belege als Host-Pfad mountet, muss **nur das dedizierte Redux-Dataset** für UID/GID 10001 beschreibbar machen. Keine Rechtevergabe an übergeordnete Datensätze, kein `chmod 777`.

### Erste Schritte

- Vereinseinstellungen öffnen und Vereinslogo hochladen.
- Mitglieder erfassen oder importieren.
- Finanzen → Konten und Kassen: Bankkonto und/oder Barkasse als **manuelles** Konto anlegen. Anfangsbestand als Buchung eintragen.
- Beiträge → Beitragsarten: Jahresbetrag als Standardtarif anlegen. Optional andere Tarife und individuelle Zuweisungen mit Ermäßigungen definieren.
- Beiträge erzeugen: Jahr und Tarif auswählen, Forderungen prüfen und bestätigen.
- Überweisung oder Barzahlung unter „Zahlung erfassen“ eintragen. Zuordnungen erfolgen nach Fälligkeit. Nicht zugeordnete Mehrbeträge bleiben im Journal; spätere Umverteilung erfordert eine Storno-/Neubuchung.
- Kategorien, Budgets, Projekte und Belege nach Bedarf pflegen.
- Kassenprüfern die Leseberechtigung „Kassenprüfung“ geben.
- Jahresberichte archivieren und vergangene Geschäftsjahre nach Prüfung abschließen.

Fehlbuchungen werden storniert und durch eine neue Buchung ersetzt. Abgeschlossene Jahre lassen sich nicht über die UI verändern. Beitragszeiträume werden nicht doppelt erzeugt, auch wenn ein neuer Tarif gewählt wird. Das Intervall bereits verwendeter Tarife bleibt unverändert. Die offenen Beiträge beziehen sich auf den heutigen Zahlungsstand des ausgewählten Beitragsjahrs, nicht auf den historischen Stichtag. Wiederkehrende Ausgaben sind Fälligkeitshinweise, keine Bankzahlungen. Auslagenerstattungen werden nach einer Freigabe als manuell ausgezahlte Ausgabe verbucht. Die Jahresautomatik archiviert einmal pro Jahr das Vorjahr, wenn dort Buchungen existieren. Nach Nachbuchungen einen neuen Bericht manuell archivieren; die Automatik schließt kein Jahr.

## Optionale Integrationen

Alle Integrationen sind standardmäßig deaktiviert, außer der lokalen Jahresberichtsautomatik. Änderungen an `.env` erfordern eine Neuerstellung der betroffenen Container.

- **SMTP:** `REDUX_SMTP=1`, SMTP-Host, Zugang, From-Adresse. Zahlungserinnerungen bewusst in der Oberfläche auslösen. Keine automatische Bankabstimmung.
- **Paperless-ngx:** `REDUX_PAPERLESS_URL` (Basis-URL) und `REDUX_PAPERLESS_TOKEN`. Dokument auswählen und „An Paperless senden“. Redux behält die Originaldatei; die gespeicherte Paperless-Referenz ist die asynchrone Import-Auftrags-ID, keine bestätigte Dokument-ID.
- **REST/n8n:** `REDUX_API_ENABLED=1`. Unter Integrationen einen vereinsbezogenen, befristeten API-Token anlegen. Schreibvorschläge nur für Finanzrollen aktivieren. Verwende HTTPS und den Header `Authorization: Bearer TOKEN`.
- **Webhooks:** `REDUX_WEBHOOK_URL` und zufälliges `REDUX_WEBHOOK_SECRET` (mindestens 32 Zeichen). Der Worker sendet JSON-Ereignisse mit IDs, Topic und Zeitstempel. Signatur `X-Redux-Signature: sha256=<HMAC-SHA256 über den unveränderten Request-Body>`. n8n muss die Signatur vor Verarbeitung prüfen und die Ereignis-ID deduplizieren. Maximal zehn Zustellversuche; fehlgeschlagene Ereignisse verbleiben in der DB.
- **Telegram:** Redux-API-Token, BotFather-Token und die eigene positive private Chat-ID eintragen. `docker compose --profile telegram up -d`. Keine Gruppenfreigabe. Befehle `/balance`, `/accounts`, `/dues`, `/expense BETRAG KONTO-ID TEXT`, `/payment BETRAG KONTO-ID FORDERUNGS-ID TEXT`. Ein Schreibbefehl liefert einen Bestätigungslink statt einer direkten Buchung. Beträge und Kontonamen werden an Telegram übertragen.
- **MCP:** `MCP_REDUX_TOKEN`, separate `MCP_BEARER_TOKEN` (mindestens 32 Zeichen), `MCP_DOMAIN` setzen. `docker compose --profile mcp up -d`. Pangolin-Ziel `http://openclubmanager-redux-mcp-1:8080`. Pfad `/mcp`, Streamable HTTP, Bearer-Authentifizierung und eigener Host. Tools: `financial_summary`, `list_accounts`, `list_dues`, `propose_booking`. Nur Clients mit statischem Bearer-Header werden unterstützt; OAuth/ChatGPT-Connector-Registrierung ist noch nicht implementiert oder getestet. Keine direkte Buchung über MCP.

API v1 und Beispiele: [docs/REDUX_API.md](docs/REDUX_API.md).

## Backup und Wiederherstellung

Vor Updates und regelmäßig eine gemeinsam konsistente Sicherung von DB und Belegen erstellen. Stoppe vor der Sicherung Schreibzugriffe (Proxy/App/Worker/Bots stoppen) und sichere PostgreSQL per logischem Dump sowie das gesamte Volume `receipts`. Bewahre die private `.env` getrennt und verschlüsselt auf. Das Datenbankpasswort ist nicht im Journal gespeichert. Lade Dateien nicht aus dem Internet nach, um ein Backup zu „ergänzen“.

```bash
umask 077
docker compose stop proxy app worker telegram mcp
docker compose exec -T db pg_dump -U openclubmanager -d openclubmanager -Fc > redux-db.dump
docker compose run --rm --no-deps --entrypoint tar app -C /data -czf - receipts > redux-receipts.tar.gz
docker compose up -d
```

Bei nicht aktivierten Profilen nur bestehende Dienste stoppen. Restore zuerst in einer isolierten Installation mit neuen Volumes testen. Datenbankdump mit `pg_restore` unter dem lokalen Datenbankadministrator und Belege mit originaler UID/GID wiederherstellen, dann Integrität, Belegzugriff und Salden prüfen. Nutze kein Upstream-Backupskript für Redux, da es die separate Belegablage nicht berücksichtigt. Die CI prüft einen isolierten Datenbank-/Beleg-Restore mit synthetischen Testdaten. Ein Restore deiner echten Installation muss separat geübt werden.

## Entwicklung und Sicherheit

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
DJANGO_DEBUG=1 python manage.py migrate
DJANGO_DEBUG=1 python manage.py test ledger
DJANGO_DEBUG=1 python manage.py runserver
```

Entwicklungsmodus nutzt SQLite. Produktion erfordert PostgreSQL. Die Legacy-Tests verwenden ausschließlich explizit aktivierte Altfunktionen. CI baut die Container und prüft einen isolierten Produktionsstack; Release-Workflow veröffentlicht nur nach erfolgreicher Prüfung von main. Die Basisimages für Python, PostgreSQL und Caddy sind per Digest fixiert. Externe unabhängige Prüfung, Image-/OS-Sicherheitsprüfung, Fixierung des veröffentlichten Redux-Image-Digests und Test auf TrueNAS stehen vor produktiver Freigabe an. Hinweise: [SECURITY.md](SECURITY.md).

## Lizenz und Herkunft

GNU Affero General Public License v3.0 only, siehe [LICENSE](LICENSE). Ursprüngliches Projekt: [AnSieger/OpenClubManager](https://github.com/AnSieger/OpenClubManager). Copyright- und Lizenzvermerke bleiben erhalten. Redux führt eigene Änderungen auf Basis des oben genannten Quellstands und neues Branding; der ursprüngliche Git-Verlauf wurde nicht in dieses neu angelegte Repository übertragen. Das unüberprüfte zusätzliche SEPA-Generator-ZIP wurde nicht übernommen. Quellcode einschließlich Änderungen muss entsprechend der AGPL zugänglich bleiben.

### Version 0.1.2-beta: Bedienung und Kontosicherheit

- Das Dashboard konzentriert sich auf Ausgaben, Einnahmen und Belege. Einstellungen bündeln Sprache, Farbschema (System, Hell, Dunkel), Dashboard, Konto, Vereinszugänge und Stammdaten.
- Vereinsadministration und Vorstand können optionale Module pro Verein ausblenden. Familien sind standardmäßig ausgeblendet. Daten und Berechtigungen bleiben unverändert; direkte Links funktionieren weiterhin.
- Zum Anlegen eines Mitglieds genügen Vor- und Nachname. Eine freie Mitgliedsnummer im Format `M-0001` wird automatisch vergeben, wenn keine Nummer angegeben ist. Aktiv ist der Standardstatus. Gruppen können direkt im Mitgliedsformular zugeordnet werden.
- Unter Einstellungen → Konto und Sicherheit können bestehende TOTP-Nutzer zehn einmalige Rettungscodes erzeugen. Neue TOTP-Einrichtungen zeigen die Codes automatisch. Codes werden nur einmal angezeigt, bei Erneuerung werden alte Codes ungültig. Nach Anmeldung mit einem Rettungscode kann die Authenticator-App innerhalb von fünf Minuten mit dem aktuellen Passwort ersetzt werden.
- Die installierbare PWA benötigt HTTPS. Sie speichert keine Vereins-, Finanz- oder Anmeldedaten im Service-Worker-Cache und führt keine Offline-Buchungen aus. Bei fehlender Verbindung erscheint eine allgemeine Offline-Seite.
- Das Update führt die Migration automatisch aus. Die Datenbank und bestehende Datenträger bleiben erhalten.
