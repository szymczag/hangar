# Email delivery and OpenPGP

Status: implemented architecture and security model.

Last reviewed: 2026-07-14.

This document explains why Hangar uses Amazon SES, what OpenPGP does and does not protect, which messages are deliberately unencrypted, and how users can verify a suspicious message. Operators should continue with [Amazon SES email operations](aws-ses-email-operations.md). Maintainers should use [Email delivery technical reference](email-technical-implementation-plan.md).

Examples use reserved domains and placeholder AWS values. Deployment-specific identifiers and credentials belong in the deployment secret system, never in this repository.

## Decision

Hangar uses the Amazon SES v2 API in `eu-central-1` for transactional delivery. The application submits raw MIME over authenticated HTTPS with a workload identity. It does not need a paid Google Workspace mailbox, an SMTP password, a stable source IP, or an IP allowlist.

Use a dedicated transactional subdomain, for example:

| Purpose                    | Example                             |
| -------------------------- | ----------------------------------- |
| Human and Workspace mail   | `example.com`                       |
| Hangar visible From domain | `hangar.example.com`                |
| Visible sender             | `Hangar <hello@hangar.example.com>` |
| SES custom MAIL FROM       | `bounce.hangar.example.com`         |
| DMARC record               | `_dmarc.hangar.example.com`         |

This separates application reputation and DNS authorization from normal human mail. The custom MAIL FROM host is an SES routing domain; it is not an inbox and must not receive Google Workspace MX records.

Running a small local Postfix/OpenDKIM relay is technically possible but does not remove the difficult work: IP reputation, reverse DNS, queue recovery, bounce and complaint processing, abuse response, blocklist monitoring, provider throttling, and delivery to large mailbox providers. A local relay in front of SES also adds another privileged queue without improving the selected trust boundary.

## Provider alternatives

The application retains provider-neutral SMTP transports, but the production deployment and feedback pipeline are optimized for SES API delivery.

| Provider              | Strength                                                                                                         | Trade-off                                                                            | Fit                         |
| --------------------- | ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | --------------------------- |
| Amazon SES, Frankfurt | Mature raw MIME, DKIM, custom MAIL FROM, suppression, configuration-set events, workload identity, usage pricing | US-headquartered processor; controller must complete its DPA and transfer assessment | Selected default            |
| Scaleway TEM, Paris   | EU provider, transactional focus, SMTP, DKIM and webhooks                                                        | Smaller ecosystem; raw PGP/MIME and event semantics require a deployment proof       | Strong sovereignty fallback |
| EmailLabs, Poland/EEA | Regional support and deliverability expertise                                                                    | Commercial plan and detailed log-retention/privacy model need review                 | Strong managed fallback     |
| Mailjet or Brevo      | Familiar European transactional products and simple onboarding                                                   | Broader marketing/contact and tracking surface                                       | Viable, less narrow         |
| Self-hosted MTA       | Full software control                                                                                            | Operational and reputation burden; often still needs a smarthost                     | Not recommended initially   |

Selecting an EU AWS region is not, by itself, a complete GDPR decision. The controller still owns the provider contract, transfer mechanism and assessment, retention, access controls, transparency, lawful basis, incident process, and current subprocessor review. This documentation is technical guidance, not legal advice.

## Threat and trust model

SPF, DKIM, DMARC, transport TLS, receipts, and OpenPGP have different jobs:

| Control        | Property                                                                       |
| -------------- | ------------------------------------------------------------------------------ |
| SPF            | Authorizes SES for the SMTP envelope domain                                    |
| DKIM           | Authenticates selected headers and message bytes for the sending domain        |
| DMARC          | Requires identifier alignment and publishes receiver policy                    |
| HTTPS/SMTP TLS | Protects a transport hop                                                       |
| OpenPGP        | Encrypts the selected MIME payload to the user's public key                    |
| Hangar receipt | Lets the signed-in user confirm that this Hangar instance recorded the message |

OpenPGP delivery is server-side encryption, not end-to-end encryption against Hangar. Hangar already processes the project data and renders plaintext before encryption. A compromised application, worker, template, or authorized operator could therefore access or alter content before it is encrypted.

For encrypted mail, SES and the recipient mailbox can still observe the sender, recipient, timestamp, Message-ID, message size, routing data, and generic outer subject. The protected subject, message body, attachments, and receipt are inside PGP/MIME.

DKIM authenticates the transmitted message and domain, but the user's mailbox UI may hide the details. The in-product receipt gives the user a separate authenticated channel. Neither mechanism proves that every link in a message is safe; users should still navigate to Hangar directly for sensitive actions.

## Email policy

Hangar has one central policy. Individual tasks cannot decide to fall back to cleartext.

### Unencrypted account mail

The following stay minimal and unencrypted even when a public key exists:

- magic sign-in and password reset;
- email verification and email change codes;
- account activation or deactivation;
- OpenPGP key activation, replacement, and removal alerts; and
- an invitation to an address that does not yet map to a Hangar user.

These messages are needed to access or recover the account. Encrypting them to a missing, expired, or lost key could permanently lock out the user or hide a key-change warning from the legitimate owner.

Every permitted cleartext account message starts with this meaning in both text and HTML:

> Security notice: This message is unencrypted because it is required to access or secure your Hangar account. To receive project and activity notifications by email, add and verify an OpenPGP public key in Profile → Security. Until then, those notifications remain available only in Hangar.

Cleartext subjects and bodies must not include project names, work-item titles, comments, exports, webhook details, or other confidential content.

### Encrypted or held notifications

Known-user invitations, project/activity notifications, exports, and operational details require a verified, unexpired public key. With a usable key, Hangar sends standards-compliant PGP/MIME. Without one, it creates a payload-free receipt and keeps the underlying notification in Hangar; it does not send a reduced cleartext copy.

A hard bounce, complaint, or active notification preference can also suppress sending. The profile page explains active address suppression, and an instance administrator can remove it only after reviewing and recording a reason.

## OpenPGP message format

Hangar uses PGP/MIME (`multipart/encrypted` as defined by RFC 3156), not inline armored text. The outer subject is, by default:

```text
Encrypted Hangar notification
```

The outer subject is the one header encryption cannot cover. It reaches the mail provider, its logs and its backups
in the clear, and anyone who can see the mailbox list can read it. An instance administrator may trade that
confidentiality for an inbox people can triage, in God Mode under Email delivery, which makes an activity
notification describe itself instead:

```text
INFRA-3 updates: Broken login flow - new comment from Ada L
```

That reveals the work item reference, its title and the first commenter to everyone handling the message. The
protected subject, body, comments, receipt and attachments remain inside the encrypted entity either way. The
setting is off unless an administrator turns it on, so an upgrade never widens what an existing instance discloses.

The real subject, text/HTML alternatives, receipt, and attachments are encrypted together before the outbox row is inserted. Remote images, trackers, embedded objects, forms, scripts, and CSS network loads are removed before encryption.

The encrypted HTML alternative retains normal email structure and safe inline styling, so protected notifications can use the same polished layouts as other transactional mail. A plain-text alternative remains present for accessibility and client compatibility.

Each user receives a separate message encrypted to the exact encryption key version selected at enqueue time. Hangar never groups recipients with different keys and never accepts or stores a private key.

## User key lifecycle

The Email security section in Profile → Security supports:

1. uploading one ASCII-armored public certificate;
2. reviewing the complete primary and selected encryption-key fingerprints;
3. receiving and decrypting an expiring challenge through the real mail path;
4. entering the challenge to activate the key;
5. sending a compatibility test; and
6. replacing or removing the key after recent authentication.

Upload alone is not enough. The encrypted challenge proves control of the corresponding private key. The existing active key remains active until a replacement completes verification.

### Enrolling before the instance switches encryption on

Enrolment does not require `EMAIL_OPENPGP_ENABLED`. Anyone can add and verify a key while encrypted notification delivery is still off, and their key starts being used the moment an administrator enables it, with no further action from them.

Gating enrolment on the flag produced the failure it appeared to prevent: nobody could hold a verified key until encryption was switched on, so the first encrypted send always went to an audience without keys — that is, in the clear. Preparing first, then switching on, is the order that actually protects the first message.

The challenge stays a real proof of possession while the feature is off. The mailer encrypts any message that names a key explicitly, independently of the instance flag, and refuses to send it at all rather than falling back to plaintext. Without durable delivery (`EMAIL_DELIVERY_V2_ENABLED`) there is no path that can encrypt, so verification is refused with a message saying so and the key stays enrolled until delivery is available.

Sending a compatibility test still requires the feature, because that operation exists to send an encrypted message rather than to prepare for one.

### Administrator-managed keys

An organisation that escrows keys can set the certificate an account's mail is encrypted to, and stop that account changing it, from **God Mode → Users → Manage key**.

**Understand what this is before using it.** A key set this way is activated without the emailed challenge. That challenge is what normally proves the account holder controls the private half; here the administrator vouches for the certificate instead. An administrator who sets a key whose private half they hold can read that person's notifications. With a key escrow that is the intended workflow. Without one it is indistinguishable from arranging to read someone's mail.

Because the two cases look identical from the outside, they are separated by evidence rather than by permission:

- every action writes an `OpenPGPAdminAction` row naming the administrator, the account, the certificate fingerprint and the stated reason. The row cannot be edited or deleted, by anyone, through the application;
- the account holder is emailed whenever their key is set this way;
- the endpoint sits behind `InstanceAdminPermission`, so it requires the console's WebAuthn second factor, not just an administrator password.

The lock is recorded against the account rather than a key. A lock attached to a key would be escaped by enrolling a new one, which is precisely what it exists to prevent. While locked, the account's own upload and removal endpoints refuse with an explanation naming the administrator as the owner of the setting; unlocking returns it to self-service and is recorded too.

Hangar rejects private-key material, malformed or oversized certificates, expired/revoked/disabled keys, signing-only certificates, weak RSA encryption keys, excessive certificate structure, and unsupported algorithms. Certificate processing is isolated and cannot retrieve keys from a network.

The user's private key remains solely in their mail client or key-management environment. It must not be pasted into Hangar, sent to support, or stored in a browser profile field.

## Client expectations

Thunderbird has native OpenPGP support and is the reference desktop workflow. Import the private key into Thunderbird, confirm that its full fingerprint matches the key shown in Hangar, and decrypt the challenge and test messages there.

For a command-line workflow, save the complete raw message and let a PGP/MIME-aware client or tool extract the `encrypted.asc` MIME part before running GnuPG. Do not copy only a rendered snippet from webmail; MIME boundaries and transfer encoding matter.

Google Workspace/Gmail webmail does not provide a universal native PGP/MIME workflow. A deployment that expects Gmail-browser users must standardize and security-review a client, extension, gateway, or local workflow before enabling encrypted notification email for those users. Hangar should not weaken the format or upload private keys to solve a client limitation.

## Verifying a suspicious email

Every message generated by the secure outbox contains a code such as:

```text
Hangar email receipt: 4A7C-91D2-0F35-A18B-CC40
```

To verify it:

1. Do not follow a link in the suspicious message.
2. Open the known Hangar URL directly and sign in.
3. Open Profile → Security → Email receipts.
4. Enter the complete receipt code.
5. Compare the sender snapshot, generic mail type, encryption mode, creation time, and delivery status.

No result means the current account and Hangar instance have no matching record; treat the email as suspicious. A result means Hangar recorded a message of that type for this user. It does not certify arbitrary message body text, so a mismatched time/type or a copied old receipt is still suspicious.

Administrators can search the instance delivery ledger by exact receipt or recipient, see provider correlation and typed failures, and review active suppressions. Neither ledger stores or displays the message body.

## Privacy boundaries

Hangar encrypts protected notifications to the user's OpenPGP key before inserting them into the durable outbox. The database contains the complete PGP/MIME ciphertext and observable routing headers, never the protected subject, body, receipt, or attachments in plaintext. Clear account messages are submitted directly to the provider and only their routing and receipt metadata is retained.

SES tags contain only an opaque outbox UUID and a low-cardinality policy class. Outer encrypted subjects are generic unless an administrator has enabled descriptive subjects, which is recorded on the outbox row as sent. Open/click tracking and message archiving must remain disabled. Raw SNS/SQS events must not be copied to logs; Hangar persists only bounded delivery metadata.

Public certificates are stored as validated public material. Access remains limited to the owner-facing lifecycle and the code path that encrypts a selected message. Private keys remain solely with users and their mail clients.

## Failure behavior

- A missed publication for an already encrypted notification is recovered from the database by the due-row dispatcher.
- A temporary provider error for an encrypted notification is retried with a bounded lease and backoff.
- Clear account mail (sign-in codes, password resets, invitations, account notices) is never durably queued. Its task runs again up to five times, after 10, 30, 60, 120 and 240 seconds, but only when the mail server certainly did not accept the message: it could not be reached, its name could not be resolved, or it refused the login, the sender, the recipient (greylisting) or the message with a temporary (4xx) code. A permanent refusal (5xx, for example a wrong password) is not tried again. This holds with and without `EMAIL_DELIVERY_V2_ENABLED`.
- Invitations, "added to a project" and the notices about a changed address or a deactivated account carry no short-lived code. They are tried on: after those five waits once more after 10 minutes and then every 15 minutes, 18 more attempts in all over about three hours. The waits of 10 and 15 minutes are up to a fifth shorter, at random, so that many waiting mails do not come due together.
- Mail that is waiting for its next attempt is a message in RabbitMQ that a worker already holds. It takes no worker process and does not hold up other tasks, and it survives a restart of the worker. A restart of the API changes nothing about it either: sign-in codes and codes for a changed address keep working until they expire after ten minutes, as long as Valkey keeps its data, and an email with such a code that is still waiting is sent. Up to 0.9.17, the API emptied the cache when it started: codes requested before stopped working, also those already delivered, and an email that was still waiting was normally not sent, with `it is no longer valid` in the log. A rollback to 0.9.17 or older starts such an API again; request a new code then.
- A mail server that takes a connection and never answers is worse than one that refuses it: each attempt holds a process of the worker for `EMAIL_SMTP_TIMEOUT_SECONDS` (30 by default), for each address of the server. So after a time-out, Hangar leaves that server alone for three minutes, or until a mail gets through: account mail that comes due goes straight to its next wait. Invitations and the notices do so from their first attempt on; if the server is still silent at their last one, they are given up. Other tasks can then be late by about one time-out each time an attempt finds out that the server is still silent. A changed server, port or encryption setting in God Mode is tried at once.
- Even a short silence can delay a sign-in code by almost nine minutes: the attempts between the second and the last one can all be skipped, unless another mail gets through first. In a test with 105 seconds of silence, codes arrived after 520 seconds, and a code is valid for 600. A new code requested after the server is back arrives at once, and the old one is then not sent.
- Three kinds of attempts are made during a silence all the same and hold a process each until the time-out: the first two and the last one of a sign-in code, a code for a changed address, a password reset or an activation notice, because somebody waits for it; every attempt of a work item notification that is not encrypted; and every attempt of an encrypted email, which only the `email` worker makes. Many of them at once still delay other tasks of the same worker.
- A mail server that answers some connections and not others also delays invitations and the notices, because each silent connection makes the waiting ones skip an attempt. After a large batch, some can take hours and a few can be given up. Send those invitations again once the server is healthy.
- A code or link that expired, was used or was replaced in the meantime is not sent. The same holds for an invitation that was withdrawn, answered or sent again (the new mail has a new link), for "added to a project" when the person was removed or the project deleted, and for the notice about a deactivated account that is active again. The notice about a changed address goes to the old and the new address and says whether the address it goes to can be used to log in to the changed account at that moment. When Hangar no longer knows which account it was, the notice only says that the address was changed. A password reset gets a new link on every attempt, unless the password, the last sign-in or the address of the account changed.
- When the response to a sent message is lost, the message may have arrived. Account mail is then not sent again, so a live token cannot be duplicated. With `EMAIL_DELIVERY_V2_ENABLED=1` this holds for every email, and the row becomes `acceptance_unknown`. Without it, a work item notification is tried again in this case and can arrive twice.
- A clear message whose worker stopped during the attempt also becomes `acceptance_unknown`. If the attempt was only slow and ends after all, its real outcome replaces that status.
- An SMTP server whose address is forbidden by policy is not tried again. The name is resolved and its addresses are checked anew on every attempt.
- A work item notification that is not encrypted is tried again by the five-minute notification run, up to five attempts. Without `EMAIL_DELIVERY_V2_ENABLED`, this also holds after a permanent refusal (5xx).
- Until its producer tries again, a clear message has the status `failed_retryable`. If nobody does within 24 hours, for example because the code expired, the row becomes `failed_permanent`.
- When account mail is given up, the worker log has one line, only as JSON. Its field `message` starts with `Account email not sent` and names the task and the kind of error. With `EMAIL_DELIVERY_V2_ENABLED=1` there are also lines that start with `Clear email` or `Encrypted email` and name the outbox row. No line has the address, the code or the link.
- Each attempt makes one request to the SES API. A lost response, a closed connection or a 5xx answer other than 503 becomes `acceptance_unknown` and is not blindly resent, also for encrypted mail. Throttling, 408 (the request did not arrive in full) and 503 (service unavailable) are tried again. AWS does not promise that a request answered with 503 had no effect, so a second copy is then possible but unlikely.
- A provider event can reconcile accepted, delivered, bounced, complained, rejected, delayed, or rendering-failure state.
- An older provider event cannot regress a newer state.
- A hard bounce or complaint activates local suppression immediately.
- A missing, revoked, or expired key never causes a cleartext fallback.
- A malformed or corrupt stored PGP/MIME row fails closed and purges no unrelated data.

## Delivery workers

Durable delivery needs two Celery consumers, and a deployment missing either fails silently rather than loudly.

| Task                                                                        | Queue    | Consumer                           |
| --------------------------------------------------------------------------- | -------- | ---------------------------------- |
| `email_notification_task.stack_email_notification` (every 5 minutes)        | `celery` | the default worker, driven by beat |
| `email_delivery_task.*` (dispatch, retry, recovery, key expiry, SES events) | `email`  | the dedicated mail worker          |

`celery.py` routes every `email_delivery_task` to the `email` queue, and the default worker consumes only `celery`, so
production can attach a narrowly scoped AWS identity to the mail worker alone. The consequence is that without a mail
worker an encrypted message is built, stored, and left at `queued` forever: the admin ledger shows the row, the sender
sees no error, and the recipient never hears anything. The due-row dispatcher does not rescue it, because that task
routes to the same unconsumed queue.

Every deployment in this repository runs one. The chart creates a `mail-worker` Deployment when `mail.enabled` is true;
both Compose files run a `mail-worker` service. All of them are the ordinary API image with `HANGAR_WORKER_QUEUE=email`,
which is the only thing that switches `docker-entrypoint-worker.sh` onto that queue.

Cleartext account mail is submitted inline by whichever process enqueued it, so magic links, password resets, and the
God Mode test message keep working with no mail worker at all. That asymmetry is worth remembering when diagnosing:
a successful test email says nothing about whether notifications can be delivered.

## Remaining deployment responsibilities

The code cannot provision or approve external controls. Before production, the operator must:

- complete the AWS contractual and privacy review;
- verify the dedicated sending identity, DKIM, custom MAIL FROM, SPF, and DMARC;
- configure configuration-set events, SNS, SQS, a dead-letter queue, alarms, and least-privilege workload identity;
- request production access and establish an intentional warm-up volume;
- test raw PGP/MIME with supported clients and controlled recipient providers;
- define a monitored Reply-To address, abuse/security contacts, and suppression recovery process; and
- monitor reputation, queue health, delivery failures, key expiry, and DNS continuously.

## Administrator settings view

When Amazon SES API delivery is active, God Mode → Email delivery shows the effective non-secret deployment
configuration: sender and reply-to, AWS region and account ID, access key ID when static credentials are used,
configuration-set names, and SNS/SQS feedback endpoints. It never displays an AWS secret access key or session token.

This view is read-only. Configure SES API delivery only through the deployment `.env` file, Helm values, and deployment
secret store. SMTP remains the in-application configurable delivery mode. The same page reports whether OpenPGP is
available; users add and verify their own public certificate in Profile → Security.

### SMTP destination policy

SMTP resolves and pins the configured hostname before connecting, rejects private,
loopback, link-local, and other non-public addresses by default, and permits only
ports listed in `SMTP_ALLOWED_PORTS` (default: `25,465,587,2525`). SMTP credentials
require STARTTLS or implicit TLS.

An operator who intentionally uses an internal relay must place its exact normalized
DNS name in `SMTP_ALLOWED_HOSTS` or its address/CIDR in `SMTP_ALLOWED_IPS`. These are
deployment-owned environment settings; they cannot be expanded from the mutable
administrator email configuration. Keep exceptions as narrow as possible and restart
the API and mail worker after changing them.
