# Deploying RayHR

This runbook covers running RayHR on one Linux server with Docker Compose, using the
production stack in [`infrastructure/deployment/`](../infrastructure/deployment). CI
builds and runs this same stack on every change, with Caddy in front. The steps below
are the same, with your own domain.

## What runs

```
             internet
                │  80, 443 (TCP and UDP)
          ┌─────▼─────┐
          │   Caddy   │  TLS certificates, HTTP→HTTPS, routing
          └──┬─────┬──┘
   edge      │     │      app
┌────────────▼┐   ┌▼──────────────────────┐
│  frontend   │   │ backend × 2 (/api/*)  │◄── prometheus (optional, loopback :9090)
│  (Next.js)  │   └──────────┬────────────┘
└─────────────┘              │                    worker, backup: also on app,
                    data (no internet)            for SMTP, AI and off-site copies
             ┌───────────────┼──────────────────┐
             │  db (Postgres 16 + pgvector)     │
             │  redis (rate-limit counters)     │
             │  migrate (runs, then exits)      │
             └──────────────────────────────────┘
```

- **Only Caddy is published.**
  - `/api/*` goes to the API replicas; everything else goes to the web app.
  - The API's `/metrics` and the database are never reachable from outside.
  - The web app has no route to the API: browsers reach the API through Caddy.
- **`migrate`** applies database migrations and exits. The API and the worker start only
  after it succeeds.
- **`backend`** runs as two replicas by default (`RAYHR_API_REPLICAS`), one process
  each. They share rate limits through Redis.
- **`worker`** runs workflows, scheduled HR jobs and email delivery, and reads documents
  added to the policy library. Scanned pages and images are read by text recognition
  (Tesseract) inside the worker, on a thread of its own, so nothing is sent anywhere and
  a long scan doesn't hold up emails or approvals. Run exactly one.
- **`backup`** makes an encrypted backup every day (see [README › Backups](../README.md#backups)).
- **Hardening:**
  - Application containers run as an unprivileged user with no Linux capabilities, no
    privilege escalation and a read-only filesystem.
  - The `data` network has no route to the internet.
  - Logs rotate at 5 × 20 MB per container.

## Requirements
- **A server:** Linux with 2 vCPUs, 4 GB of memory and 40 GB of disk is enough to start.
  Add disk for documents (they're stored in the database) and backups.
- **Docker Engine with the Compose v2 plugin,** a current release. CI tests the stack
  with the versions GitHub's Ubuntu runners ship.
- **A DNS name** (A and/or AAAA record) pointing at the server.
- **Open ports:**
  - Inbound: 80 and 443 from the internet (443/udp too for HTTP/3), plus SSH from where
    you administer it. Docker bypasses `ufw` for published ports, and only Caddy
    publishes any.
  - Outbound: HTTPS for Let's Encrypt and your AI provider and SSO provider, and SMTP.
- **An age key pair for backups,** made on your own machine, not the server (see
  [README › Backups › Set up](../README.md#set-up)). The server only needs the public key.
- **An SMTP account,** recommended. Without one, invitations and password links aren't
  emailed; the command line prints them instead.

## Images
Pushing a version tag (`v0.27.0`) runs the
[Release workflow](../.github/workflows/release.yml). It publishes
`ghcr.io/<owner>/rayhr-backend`, `-frontend` and `-backup`, tagged with the version
and `major.minor`, where `<owner>` is the GitHub account or organisation that owns the
repository, in lower case. Set `RAYHR_IMAGE_PREFIX` to `ghcr.io/<owner>/rayhr` to match.
If the repository moves to another owner, push the next tag from there and change the
prefix. The tag must match the version in `backend/pyproject.toml` and
`frontend/package.json`, or nothing is published.

New GitHub packages are private. Either make the three packages public (Package settings
› Change visibility), or log the server in with a token that has `read:packages`:
```bash
docker login ghcr.io -u <github-user>
```

You can also build the images on the server from the checkout with
`docker compose build`, tagged with any `RAYHR_VERSION` you like.

The backend image reads English scans. For other languages, build it with Tesseract's
codes, for example `docker compose build --build-arg OCR_LANGUAGES="eng fra" backend`,
and set `RAYHR_OCR_LANGUAGES=eng+fra` in `.env`. The preflight
(`docker compose run --rm --no-deps backend python -m app.manage check`) reads a test page
and says whether text recognition works.

## First deployment
1. **Get the release** on the server:
   ```bash
   git clone --branch v0.27.0 https://github.com/<owner>/RayHR.git rayhr
   ```
   ```bash
   cd rayhr/infrastructure/deployment
   ```
2. **Write the settings.** Copy the example, then lock it down:
   ```bash
   cp .env.example .env && chmod 600 .env
   ```
   Fill it in:
   - `RAYHR_VERSION`, `RAYHR_IMAGE_PREFIX` (see [Images](#images)) and `RAYHR_DOMAIN`.
   - The secrets. Generate each one with `openssl rand -hex 32`, so it is safe inside
     database URLs: `POSTGRES_SUPERUSER_PASSWORD`, `RAYHR_DB_PASSWORD`,
     `RAYHR_JWT_SECRET` and, for monitoring, `RAYHR_METRICS_TOKEN`.
   - `RAYHR_SECRETS_KEY`, if you'll use single sign-on (the file shows how to make one).
   - `RAYHR_BACKUP_AGE_RECIPIENTS`: your age public key. The stack won't start without it.
   - SMTP, and optionally an AI provider.

   `.env` is git-ignored. Keep a copy of it, with the backup key, somewhere safe off the
   server: restoring needs `RAYHR_SECRETS_KEY`.
3. **Start:**
   ```bash
   docker compose pull
   ```
   ```bash
   docker compose up -d
   ```
   On first start, Postgres creates the application role as an ordinary role (so
   row-level security applies to it), `migrate` builds the schema, and Caddy fetches the
   certificate. `docker compose ps -a` should show `migrate` exited with code 0 and the
   rest running, with `backend` healthy.
4. **Preflight:**
   ```bash
   docker compose run --rm --no-deps backend python -m app.manage check
   ```
   It lists every unsafe setting and checks the database, migrations, row-level security
   and Redis. It exits non-zero if anything would stop RayHR running safely. Warnings,
   such as email not being configured, are yours to decide on.
5. **Smoke test** from your own machine:
   ```bash
   infrastructure/deployment/smoke-test https://hr.example.com
   ```
   It checks health, HTTPS and its redirect, security headers, and that metrics and API
   docs aren't exposed.
6. **Create the first organisation** and invite its administrator:
   ```bash
   docker compose run --rm --no-deps backend python -m app.manage create-organisation \
     --name "Acme Ltd" --slug acme --country GB --timezone Europe/London \
     --admin-email ada@acme.example --admin-name "Ada Lovelace"
   ```
   It prints a one-time link to choose a password, valid for 7 days, and emails it too
   if SMTP is set up. Anyone who opens the link first can use it, so treat it like a
   password. The creation is recorded in the organisation's audit trail as the command
   line.
7. **Sign in** and finish in the app:
   - Invite your colleagues: Settings › Users.
   - Send yourself a test email: Settings › General.
   - Set up single sign-on, if you use it: Settings › Single sign-on.
   - Choose what the AI assistant may do: AI Agents › Settings. It stays off without an
     AI provider key.

## Running it
- **Status and logs:**
  ```bash
  docker compose ps -a
  ```
  ```bash
  docker compose logs -f --since 10m backend worker
  ```
  Logs are JSON lines with request ids, which also appear on audit events.
- **More API capacity:** set `RAYHR_API_REPLICAS`, then run `docker compose up -d`.
  Caddy finds new replicas within 10 seconds. Keep exactly one worker.
- **A locked-out administrator:**
  ```bash
  docker compose run --rm --no-deps backend python -m app.manage issue-link --email ada@acme.example
  ```
  It prints a fresh link: an invitation if they never signed in, otherwise a password
  reset. Older links stop working. It doesn't apply to accounts that sign in with
  single sign-on.
- **Monitoring:**
  ```bash
  docker compose --profile monitoring up -d
  ```
  This adds Prometheus. It scrapes every API replica with `RAYHR_METRICS_TOKEN` and
  evaluates RayHR's alert rules. Its UI listens on the server's loopback only:
  ```bash
  ssh -L 9090:localhost:9090 <server>
  ```
  Then open http://localhost:9090/alerts. Prometheus shows alerts but doesn't send
  them: to be notified, point it at an Alertmanager, or scrape the API from your
  existing monitoring instead.
- **Backups** run daily into the `rayhr-backups` volume. Copy them off the server
  (`RAYHR_BACKUP_UPLOAD_CMD`) and check restores regularly. All of
  [README › Backups](../README.md#backups) applies; run its `docker compose` commands from
  this directory.

## Phone app
RayHR is an installable web app: no app store is needed.
- **Android** (Chrome, Edge, Samsung Internet): sign in, then choose *Install the app* in
  the menu under your name, or the browser's own *Install app* / *Add to Home screen*.
- **iPhone and iPad** (Safari): Share › *Add to Home Screen*.

It then opens in its own window with the RayHR icon, and it's always the version on the
server: there's nothing to update on the phone. Its service worker (`public/sw.js`) keeps
one thing on the device, a page saying there's no connection. HR data is never stored
there: API responses are sent `Cache-Control: no-store`, and the service worker passes
every request straight to the network.

**An Android app (APK) for Google Play or for installing directly.** This is optional.
Google's [Bubblewrap](https://github.com/GoogleChromeLabs/bubblewrap) wraps the
deployed site in an Android app (a Trusted Web Activity), which opens it full-screen
in Chrome. Do this once the site is live on its final domain, on your own computer (not
the server). The organisation should own the signing key, because whoever holds it
controls every future update of the app.
1. Install Bubblewrap (it offers to fetch the Java and Android tools it needs):
   ```bash
   npm install -g @bubblewrap/cli
   ```
2. Create the project from the live manifest. Choose a package name you own, such as
   `com.yourcompany.rayhr`, and let it create the signing key:
   ```bash
   bubblewrap init --manifest https://hr.example.com/manifest.webmanifest
   ```
3. Build it. You get a signed APK to install directly, and an app bundle for Google Play:
   ```bash
   bubblewrap build
   ```
4. Tell the site about the app, or Android shows it with a browser address bar. Put
   the package name and the key's SHA-256 fingerprint in `.env`. Bubblewrap prints the
   fingerprint, and so does `keytool -list -v -keystore android.keystore`. With Google
   Play, also add the *app signing key* fingerprint from Play Console › Setup › App
   signing, separated by a comma:
   ```bash
   RAYHR_ANDROID_PACKAGE=com.yourcompany.rayhr
   RAYHR_ANDROID_CERT_FINGERPRINTS=AB:CD:...:EF
   ```
   Then restart the web app:
   ```bash
   docker compose up -d frontend
   ```
   `https://hr.example.com/.well-known/assetlinks.json` should now show them. A value
   in the wrong format is ignored, and `docker compose logs frontend` says why.
5. Keep `android.keystore` and its passwords with the backup key, away from the
   server. Without them you can't publish updates to the same app.

The app is the same site, so web releases reach it at once. Rebuild it only to change
its name, icon or package.

## Upgrading
1. Read the [changelog](CHANGELOG.md) for the versions in between.
2. Take a backup:
   ```bash
   docker compose run --rm --no-deps backup create
   ```
3. Check out the new release and set `RAYHR_VERSION` to it in `.env`. Compare
   `.env.example` with your `.env` for new settings.
4. Pull and restart:
   ```bash
   docker compose pull
   ```
   ```bash
   docker compose up -d
   ```
   `migrate` runs first, and the API and worker are replaced only if it succeeds. Expect
   a short interruption while the API restarts, usually seconds: Caddy retries a request
   that can't reach a replica for up to 10 seconds. Upgrade outside working hours.
5. Run the preflight and the smoke test again.

If `migrate` fails, the old containers keep running.
```bash
docker compose logs migrate
```
That shows why. Fix the cause, or roll back.

## Rolling back
Migrations are written so the previous release keeps working on the newer schema. To go
back one release:
1. Set `RAYHR_VERSION` back.
2. Run `docker compose up -d`.

`migrate` sees the newer schema and leaves it as it is.

If the upgrade damaged data, restore the backup from step 2 of the upgrade instead (next
section), with the release it was taken from.

## Restoring after a disaster
1. On the same or a new server, do steps 1–2 of the first deployment with the **same**
   `.env` values. A new server needs only DNS pointed at it.
2. Start just the database:
   ```bash
   docker compose up -d db
   ```
3. Restore with the backup's private key, as in
   [README › Backups › Restoring](../README.md#restoring), from this directory. For a
   backup fetched from off-site, put its three files (`.dump.age`, `.sha256`, `.json`) in
   one directory, mount it with `-v /path/to/dir:/restore:ro`, and restore
   `/restore/<file>.dump.age`.
4. `docker compose up -d`. Then run the preflight and the smoke test.

## Security checklist
- [ ] `.env` is `chmod 600`, and a copy is kept with the backup key, away from the server.
- [ ] The preflight passes.
- [ ] The smoke test passes against the public address.
- [ ] Only SSH, 80 and 443 are open; SSH uses keys.
- [ ] Off-site backups are on, and a restore check has passed.
- [ ] The host applies security updates (e.g. `unattended-upgrades`), and you upgrade
      RayHR as releases come out.
- [ ] Monitoring alerts reach a person.
- [ ] If you publish an Android app: its signing key is kept off the server with the
      backup key.
- [ ] Behind a load balancer or CDN: its addresses are in `trusted_proxies` in the
      Caddyfile, so sign-in limits and the audit trail see real client addresses.

## Troubleshooting
| Symptom | Look at |
|---|---|
| No certificate, or a browser TLS error | `docker compose logs caddy`. DNS must point at this server and port 80 must be reachable for Let's Encrypt's check. Let's Encrypt limits failed attempts per hour, so fix the cause before restarting. |
| `backend` never becomes healthy | `docker compose logs migrate backend`, then the preflight. A database password containing `@`, `/` or `:` breaks the database URL: use hex. |
| The stack refuses to start: "set in .env" | A required value is empty. The message names it. |
| Emails aren't sent | `docker compose logs worker`, and Automation Studio › Email. Check `RAYHR_SMTP_*` and `RAYHR_EMAIL_FROM`; the worker needs outbound SMTP. |
| Scanned documents in the policy library say they can't be read | The preflight's text recognition line. Recognition runs in the worker with a 64 MB `/tmp`; a page that takes over a minute, or a document over 10 minutes, is stopped and HR sees why. `RAYHR_OCR_MAX_PAGES` caps scanned pages per document (50). |
| `/api/v1/health/ready` says `behind` | `migrate` hasn't run for this release: `docker compose up -d migrate`, then `docker compose logs migrate`. |
| Sign-in limits hit everyone at once | Every request appears to come from one address: a load balancer or CDN in front of Caddy that isn't in `trusted_proxies`. |
