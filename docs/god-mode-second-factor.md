# Second factor for the God Mode console

The instance-admin console at `/god-mode` holds authority over the whole
instance. It is deliberately **not** covered by `SSO_ENFORCED_DOMAINS`: it checks
the password directly rather than going through the provider adapters, which is
what stops an administrator locking themselves out by pinning their own domain.
The consequence is that its password used to be the only control in front of it.

A WebAuthn security key is now required in addition to that password, for every
instance administrator.

## What changes for administrators

Signing in becomes two steps. The password step no longer creates a session — it
records who proved a password and sends the browser to the second factor. An
administrator with no key registered is sent to enrollment instead and cannot
open the console until they register one.

Enrollment is open only to an administrator who has **never** had a key. Once a
key exists, a password alone can never register another one: a further key is
added from a signed-in console session, or after a shell reset.

### One sign-out after upgrading to 0.9.7

A signed-in session on an admin path is honoured only if the console sign-in
marked it (`ADMIN_SESSION_KEY`), with or without `ADMIN_WEBAUTHN_REQUIRED`.
Console sessions opened before the upgrade do not carry the marker, so each
administrator is signed out of God Mode once and signs in again (password, then
key). Application sessions are not affected.

### When a key is disabled

Hangar disables a key whose signature counter goes backwards, because that is
what a copied authenticator looks like (see [What is enforced](#what-is-enforced)).
In the same step it ends **every session of that administrator** — console and
application alike — and discards the sign-in that presented the regressed
counter. The copy only works together with the password, so whoever used it
first may already be signed in, and the same password opens the application;
disabling the key on its own would stop only the next sign-in. The client still
receives the generic `ADMIN_2FA_VERIFICATION_FAILED`, so the caller cannot tell
that it was recognised as a copy. The server logs the event to the
`plane.security` logger with the credential id and the number of sessions
ended.

A disabled key still counts as enrolled. If it was the administrator's only
active key:

- the next password sign-in is refused with `ADMIN_2FA_CREDENTIAL_DISABLED`
  (5198), and the console says the key was disabled and has to be reset from a
  shell on the server. It does **not** offer enrollment, so whoever holds only
  the password cannot replace the key that was just flagged;
- a sign-in already waiting for its key gets the same answer from the
  assertion step, and its pending state is discarded;
- the registration endpoints refuse with the same code, both for a pending
  enrollment and for a console session that was already signed in. Detection
  has already ended such sessions; the refusal is the second line of defence
  for one that completes its sign-in concurrently.

An administrator who still has another active key signs in again with it as
usual; their earlier sessions were ended at detection. The way back for one who
does not is the reset under [Recovery](#recovery), which removes the disabled
key together with the others.
Treat a disabled key as a possible compromise: check who signed in recently
(`--list` shows each key's last use) before resetting, and consider changing
the password, since the copy was presented together with it.

**Deploying this signs every administrator out.** Existing sessions carry no
second-factor marker, so they stop being accepted. That is intended.

## Requirements

WebAuthn is a browser API with two hard constraints that are not ours to relax:

- **The console must be served over HTTPS**, except on `localhost`. An instance
  reachable only over plain `http://` at a real hostname cannot use security keys
  at all.
- **The relying-party ID must match the console's origin.** See below.

Before enabling this on an existing instance, sign in once immediately after
deploying, while you still have a shell open.

## Configuration

| Setting                           | Default  | Meaning                                                         |
| --------------------------------- | -------- | --------------------------------------------------------------- |
| `WEBAUTHN_RP_ID`                  | derived  | Relying-party ID. Derived from `ADMIN_BASE_URL`, else `WEB_URL` |
| `WEBAUTHN_RP_NAME`                | `Hangar` | Name shown by the authenticator                                 |
| `WEBAUTHN_ALLOWED_ORIGINS`        | derived  | Comma-separated exact origins an assertion may come from        |
| `ADMIN_WEBAUTHN_REQUIRED`         | `1`      | Set to `0` only to recover a locked-out instance                |
| `ADMIN_2FA_PENDING_ASSERT_WINDOW` | `300`    | Seconds a password-verified sign-in may wait for its key        |
| `ADMIN_2FA_PENDING_ENROLL_WINDOW` | `900`    | The same, for enrollment                                        |
| `ADMIN_2FA_CHALLENGE_TTL`         | `300`    | Seconds a challenge stays valid                                 |
| `ADMIN_2FA_MAX_ATTEMPTS`          | `5`      | Failures before the pending state is discarded                  |

### Getting the relying-party ID right

This is the one setting that can lock everyone out, so it is worth a minute.

The RP ID is checked by the **browser**, against the origin of the page that
calls `navigator.credentials` — the admin panel, not the API. It must be the
panel's host, or a parent domain of it. Anything else fails inside the browser
with a `SecurityError`, before a request reaches Hangar.

| Deployment                     | Panel origin                                                           | Correct `WEBAUTHN_RP_ID`              |
| ------------------------------ | ---------------------------------------------------------------------- | ------------------------------------- |
| Panel under the app (default)  | `https://hangar.example.com`                                           | derived — leave unset                 |
| Local development              | `http://localhost:3001`                                                | derived — leave unset                 |
| **Panel on its own subdomain** | `https://admin.example.com` while the app is `https://app.example.com` | **`example.com`** — set it explicitly |

In the third case the derived value would be `admin.example.com`, which stops
working the moment the app origin is also allowed. Use the shared parent. That
is safe because the _server_ still pins the acceptable origins exactly, so an
assertion obtained by another subdomain fails verification here.

Hangar refuses to issue options for a configuration the browser would reject and
returns `ADMIN_2FA_NOT_CONFIGURED` naming the values that disagree, rather than
letting it fail silently in the console.

## Recovery

There are no recovery codes. A lost key, or one disabled as copied, is reset
from a shell:

```bash
python manage.py disable_instance_admin_2fa --email admin@example.com --list
python manage.py disable_instance_admin_2fa --email admin@example.com
```

`--list` is read-only. The reset removes that administrator's credentials and,
unless `--keep-sessions` is passed, every live session of that user —
application and console alike — if the key was lost together with the laptop,
leaving the thief's session alive would defeat the point. They enroll a new key
at the next sign-in. After clone detection the sessions are already gone (see
[When a key is disabled](#when-a-key-is-disabled)); the reset ends any opened
since.

The command works when the message broker is down, which is deliberate: recovery
must not depend on a healthy instance.

**Register a second key.** With CLI-only recovery, one key means one hardware
failure away from needing server access.

## What is enforced

| Property                                    | How                                                                                                                                                                                                                                   |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A password alone opens nothing              | The password step never creates a session; `request.user` stays anonymous                                                                                                                                                             |
| A half-authenticated session grants nothing | `InstanceAdminPermission` additionally requires a completion marker                                                                                                                                                                   |
| Only a console sign-in opens the console    | A signed-in session on an admin path must carry the marker that only the console sign-in sets (`ADMIN_SESSION_KEY`); an application session sent as the admin cookie is signed out. This holds with `ADMIN_WEBAUTHN_REQUIRED=0` too   |
| A challenge is used once                    | Conditional `UPDATE`, not read-then-write, so concurrent verifies cannot both win                                                                                                                                                     |
| A challenge belongs to one session          | Bound to the issuing session key                                                                                                                                                                                                      |
| Registration cannot authenticate            | Challenges carry a purpose                                                                                                                                                                                                            |
| A cloned authenticator is caught            | Signature-counter regression disables the credential and ends every session of its administrator, atomically. The counter is checked and advanced under a row lock, so a copy used at the same moment as the real key is still caught |
| A disabled key is not a way back in         | A disabled key counts as enrolled: password sign-in is refused and registration stays shut until the shell reset                                                                                                                      |
| A password enrolls only the first key       | A pending enrollment is refused once any key exists                                                                                                                                                                                   |
| A key cannot be claimed twice               | `credential_id` is unique instance-wide, at the database level                                                                                                                                                                        |
| Guessing is bounded                         | Dedicated throttles plus a per-session attempt cap                                                                                                                                                                                    |

Every cryptographic failure answers the same error code, so the response cannot
distinguish an unknown credential from a bad signature.

Signature counters are only checked when the authenticator uses them — many
report zero forever, and treating that as a clone would lock those devices out.
The check is ours rather than the library's, because py_webauthn only rejects a
regressed counter; disabling the credential needs the distinction between a bad
signature and a cloned key.

Registration and assertion are covered end to end by a software authenticator
(`plane/tests/support/webauthn_device.py`) that produces real ES256 signatures,
so the verification path is exercised rather than assumed. What that cannot
cover is the browser itself: whether a given deployment's relying-party ID
satisfies Chrome is a property of the browser and of DNS, so **test one real
sign-in with a real key before enabling this on an instance you care about**.

## Scope

This is a **second factor**, not a passkey: credentials are registered
non-resident with preferred user verification, and the password remains
required. Passwordless sign-in would change the recovery story and is a separate
decision.
