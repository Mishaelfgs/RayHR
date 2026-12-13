# Handing over RayHR

This note is for the organisation taking ownership of RayHR. It says what you're
receiving, what you need to provide, how to take over the code and go live, and what
looking after it involves. The technical detail lives in the other documents, which are
linked at each step.

## What RayHR is
RayHR is a web application for running HR. Your staff use it in a browser on a
computer or phone, and it can be installed on a phone like an app. It runs on a server
you control. Your employees' data stays in your own database on that server and isn't
sent to anyone else. The one exception is the optional AI assistant: when you turn it
on, the questions people ask it go to the AI provider you choose.

It can serve more than one organisation from one installation. Each organisation's data
is kept apart by the database itself, not only by the application.

## What's in it
- **People:** a directory and employee records, with a history of every change.
  Departments, positions and emergency contacts. Leavers are handled through an
  approval.
- **Leave and attendance:**
  - leave types, bank holidays, balances, requests approved by line managers, yearly
    carry-over and monthly accrual;
  - clocking in and out, timesheets and corrections.
- **Recruitment:** requisitions, vacancies, a candidate pipeline, and hiring straight
  into an employee record.
- **Performance:** review cycles, goals and check-ins, and self-assessment, then manager
  review, then acknowledgement.
- **Learning:** a course catalogue, assignments, verified completions, certificate
  expiry and mandatory-training compliance.
- **Documents:** employee and company documents with access levels, read
  acknowledgements, expiry tracking and letter templates.
- **Policy library:** HR's policies, searchable, with versions that take effect on their
  dates. Scanned documents are read on the server.
- **Approvals, notifications, email and automation:**
  - an approval centre;
  - workflows that notify people, ask for approval and wait;
  - scheduled HR jobs;
  - email delivery.
- **Insight:** a command centre, workforce analytics, and standard and custom reports as
  Excel or CSV, run when needed or on a schedule.
- **AI assistant (optional):** answers questions and prepares requests, such as booking
  leave, within each person's own permissions, citing your policies.
- **Administration:** users and roles, single sign-on with your identity provider, an
  audit trail that can't be edited, rate limits, monitoring, daily encrypted backups and a
  production deployment.

The [README](../README.md#what-works-today) lists every feature and how it's tested.

## Decisions that stay with people
RayHR was built so that people, not software, make decisions about people:
- AI never rates, hires, rejects, disciplines, dismisses or changes pay. It describes
  evidence and prepares requests; a person approves them.
- High-risk actions, such as ending someone's employment, need an approval from a second
  person.
- Leave balances, analytics and reports are worked out by fixed rules, never by AI.
- Everyone sees only what their role allows, in the app, in reports and through the
  assistant.

## Not built yet
These are recorded as later work in the [roadmap](roadmap.md):
- **Attendance:** shift rotas, overtime rules and payroll export.
- **Recruitment:** job-board publishing and interview scheduling.
- **Performance:** calibration, 360 feedback and configurable review forms.
- **Learning:** skills tracking, learning paths and links to outside training platforms.
- **Documents:** versioning, e-signature and approval before letters are issued.
- **Automation:** more workflow step types and a visual designer.
- **Operations:**
  - point-in-time recovery and restoring a single organisation;
  - storing documents outside the database;
  - running across several servers.

The AI assistant has an evaluation suite. Run it against the AI model you choose before
turning the assistant on for staff (see [README › AI evaluation](../README.md#ai-evaluation)).

## What you need to provide
Open these accounts in your organisation's name, paid for by you, so that you hold the
logins and control the data. Whoever helps you set up can be given temporary access and
have it removed afterwards.

| What | Why | Notes |
|---|---|---|
| A Linux server | Runs RayHR and its database | 2 CPUs, 4 GB memory and 40 GB disk to start; more disk for documents and backups ([requirements](deployment.md#requirements)) |
| A domain name | The address staff use, e.g. `hr.yourcompany.com` | Point it at the server. HTTPS certificates are automatic |
| An email (SMTP) account | Invitations, password links and approval emails | Without one, links have to be passed on by hand |
| Somewhere off the server for backups | So a lost server doesn't mean lost data | Any storage you can copy files to ([README › Backups](../README.md#backups)) |
| A GitHub account or organisation | To own the code and publish its releases | See the next section |
| An AI provider account (optional) | The AI assistant | OpenAI or any OpenAI-compatible provider. Without one, the assistant stays off |
| Your identity provider (optional) | Single sign-on, e.g. Microsoft Entra ID, Google or Okta | Set up in RayHR's settings once it's running |
| A Google Play developer account (optional) | Only to list an Android app in Google Play | Not needed for installing from the browser |

## Taking over the code
The code is in a GitHub repository, with its full history.
1. **Transfer it.** The current owner opens the repository's *Settings › General ›
   Transfer ownership* and names your GitHub account or organisation. You accept the
   transfer. Everything moves with it: history, pull requests and releases.
2. **Point deployments at your releases.** Release images are published under the
   repository's owner. Push the next version tag from your repository (see
   [Images](deployment.md#images)) and set `RAYHR_IMAGE_PREFIX` to
   `ghcr.io/<your-account>/rayhr` on the server.
3. **Decide who keeps access.** If the developer will keep maintaining it, add them as a
   collaborator. If not, nobody outside your organisation needs access.
4. **Agree the terms in writing.** The repository has no licence file. Who owns the code,
   and what support continues after handover, belong in your agreement with the
   developer.

## Going live
The [deployment runbook](deployment.md) has every command. In outline:
1. On the server, get the release and fill in its settings file. Passwords and keys are
   generated on the server and stay there: don't send them by email or chat.
2. Make the backup key pair on your own computer and keep its private half safe. Only
   the public half goes on the server. Without the private half, backups can't be
   restored.
3. Start RayHR, then run the preflight check and the smoke test. Both must pass.
4. Create your organisation and its first administrator, who gets a link to choose a
   password.
5. Sign in to invite colleagues, send a test email, and set up single sign-on and the AI
   assistant if you use them.

Try it first with made-up data, and check that a backup restores, before entering real
employee information.

## On phones
Staff can install RayHR from the browser: on Android, *Install the app* in the menu
under their name; on iPhone, Share › *Add to Home Screen*. It's always the current
version, and it doesn't keep HR data on the phone.

If you want an Android app in Google Play, it can be built from the live site with
Google's Bubblewrap tool, signed with a key your organisation keeps
([runbook › Phone app](deployment.md#phone-app)).

## Looking after it
- **Updates.** New versions are listed in the [changelog](CHANGELOG.md). Upgrading is a
  backup, a pull and a restart ([runbook › Upgrading](deployment.md#upgrading)). Rolling
  back is documented too. Keep the server's own security updates switched on.
- **Backups.** They run every day and are checked weekly by restoring into a scratch
  database. Make sure the off-site copy is on and that alerts reach someone.
- **Keys and passwords.** Keep a copy of the settings file and the backup key together,
  away from the server. Restoring needs both. Change them if someone who had them leaves.
- **Access.** Review who has administrator and HR roles from time to time, and
  deactivate leavers. Deactivation ends their sessions at once.
- **The audit trail** records sign-ins, changes, approvals, downloads and AI actions. It
  can't be edited, including by administrators.
- **Your obligations.** RayHR holds personal data about your employees. Your
  organisation is responsible for it under data protection law: decide who may see what,
  how long records are kept, and how you answer requests from employees.

## Where things are
| Document | For |
|---|---|
| [README](../README.md) | What works, running it for development, tests, backups, settings |
| [Deployment runbook](deployment.md) | Going live, upgrading, rolling back, restoring, phone app, security checklist |
| [Architecture](architecture.md) | How it's built and how data is protected |
| [Roadmap](roadmap.md) | What's done and what's planned |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Handover checklist
- [ ] The repository is transferred and accepted.
- [ ] The server, domain, email, backup storage and any AI or Play accounts are in the
      organisation's name.
- [ ] RayHR is deployed from a release published by the organisation's repository.
- [ ] The preflight and smoke test pass against the live address.
- [ ] The backup key's private half and a copy of the settings file are stored safely,
      away from the server, by the organisation.
- [ ] A backup has been restored successfully.
- [ ] The organisation's administrator has signed in, and temporary access for anyone
      else has been removed.
- [ ] Support after handover is agreed in writing.
