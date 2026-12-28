# Federated SSO security and migration

Status: operator security and migration guide for OAuth, OpenID Connect, and SAML 2.0.

Last reviewed: 2026-07-14.

This guide is for self-hosted Hangar administrators and security engineers. It
explains the federated identity boundary, shows how to configure stable provider
identifiers, and provides a fail-closed migration procedure for existing users.
It does not cover identity-provider enrollment, group provisioning, SCIM, or
generic Django authentication administration.

Keep at least one tested local administrator account while changing SSO. Do not
disable the local recovery path until the new provider has passed a controlled
sign-in test.

## Security model

Hangar binds a federated account to this immutable tuple:

```text
provider + issuer + subject format + subject
```

The database stores a length-framed SHA-256 key for that tuple and enforces its
global uniqueness. The user, provider, issuer, subject format, and subject cannot
be changed after the binding is created. A changing email address updates profile
metadata; it does not transfer the binding to another user.

Email is an asserted attribute, not an account identifier. Hangar requires a
verified email from Google and OIDC. SAML attributes are accepted only after the
signed assertion, issuer, audience, destination, request correlation, time window,
and replay checks pass. If a new federated identity presents the email of an
existing local user, Hangar fails with `SSO_ACCOUNT_LINK_REQUIRED`; it never links
the account by email automatically.

| Provider | Issuer                             | Subject                                               | Subject format                                   |
| -------- | ---------------------------------- | ----------------------------------------------------- | ------------------------------------------------ |
| Google   | `https://accounts.google.com`      | ID-token `sub`                                        | Empty                                            |
| OIDC     | Exact configured/discovered issuer | Validated ID-token `sub`                              | Empty                                            |
| SAML     | Configured IdP entity ID           | Configured stable subject attribute, otherwise NameID | `attribute:<name>` or the asserted NameID format |

Transient SAML NameIDs are rejected. Use a persistent, non-reassigned identifier.
Do not use email as `SAML_ATTR_SUBJECT` unless the IdP contract guarantees that the
value is immutable and never reassigned.

### Login and invitation behavior

- New federated sign-up requires the instance sign-up policy or one active
  invitation for the asserted email.
- Invitations expire after seven days, can be revoked, and authorize sign-up and
  membership only once. Resending one replaces its token, so the earlier link
  stops working, and starts a new seven days. The migration gives legacy pending
  invitations a seven-day expiry.
- Deactivated users and bot users cannot authenticate through federated SSO.
- Conflicting bindings and concurrent unique-key races fail closed and roll back
  user, invitation, token, and identity changes together.
- Profile synchronization and avatar downloads happen after the identity
  transaction and cannot change account ownership.

## Configuration reference

Configuration can be supplied through the instance administration UI or through
environment variables during initial instance configuration. Client secrets are
stored as encrypted instance configuration. Restart behavior depends on how the
deployment applies environment and instance settings; use a normal rollout after
changing deployment secrets.

### Where settings are read from

By default (`SKIP_ENV_VAR` unset, or `1`) the **stored configuration is
authoritative** and an environment variable only supplies the initial value for a
key that is not stored yet. Editing a setting in the administration UI therefore
takes effect, and a stale environment variable of the same name does not override
it after a restart.

If the deployment sets `SKIP_ENV_VAR=0`, that reverses: values are read from the
environment and stored configuration is ignored. Because every form in the
administration UI would otherwise still render and still submit, in that mode the
configuration API refuses writes with `409 Conflict`, the UI shows a banner
explaining that the deployment owns these settings, and its controls are
disabled rather than left inviting a click that can only fail. The current mode
is reported to the UI as a read-only `CONFIGURATION_SOURCE` entry (`database` or
`environment`); it cannot be set through the API.

A write naming a setting this instance stores no row for is refused with
`400 Bad Request` naming the setting, rather than reported as a success that
changed nothing. That happens when a panel is newer than the API it talks to, or
when an instance was upgraded without its configuration being seeded. The panel
shows the server's reason as given — refusals from this endpoint always describe
something the administrator has to act on, so replacing them with a generic
failure message loses the only useful part.

A small number of settings are deliberately environment-only regardless of this
mode — see the egress policy below.

### Domain policy

These govern which provider owns an email domain and where its users land.

**Roles are written by name** — `member`, `admin`, `guest`. An entry naming a role
the parser does not recognise is dropped whole, deliberately, so that an unknown
role cannot become a privileged one. Numeric roles are also read, because the
administration panel wrote them for one release and every such entry was
discarded — auto-join configured from the panel between `rc.30` and `rc.32` never
ran. If a policy from that period looks correct and does nothing, re-save it from
the panel or rewrite the role by name.

A domain may name **several workspaces**; list them as separate comma-separated
entries sharing the same domain.

They are edited in the administration UI under **Authentication → Domain policy**,
which presents them as one row per domain — tick the providers, choose the
workspace and roles — and composes the stored strings below for you. The formats
are documented because they are also settable through the environment, and
because a stored value is what an incident response will look at.

| Setting                    | Meaning                                                                                        |
| -------------------------- | ---------------------------------------------------------------------------------------------- |
| `SSO_ENFORCED_DOMAINS`     | Domains pinned to a provider, as `corp.com=google`, `corp.com=oidc;saml`, or a bare `corp.com` |
| `SSO_AUTO_JOIN_WORKSPACES` | Workspaces joined on sign-in, as `corp.com=workspace-slug:role`                                |
| `SSO_AUTO_JOIN_PROJECTS`   | Projects joined on sign-in, as `corp.com=workspace-slug/IDENTIFIER:role`                       |

Two invitation settings sit beside these. `RESTRICT_INVITES_TO_SSO_DOMAINS=1`
(the **Only invite addresses on these domains** box on the same page, off by
default) refuses workspace and project invitations to any address outside the
pinned domains, in the app and in the API. Who may send a workspace invitation at
all is `ALLOW_MEMBERS_TO_INVITE`, set under **Workspaces → Members can invite to
workspaces** and described in
[the authorization model](authorization-model.md#workspace-invitations): off by
default, so only workspace admins invite. The same right is needed to invite
somebody from outside the workspace to a project; see
[project invitations](authorization-model.md#project-invitations).

A listed domain may be asserted **only** by the providers named for it. Every other
enabled method — password, magic code, and the remaining providers — is refused for
that domain on both sign-up and sign-in. This is what prevents an attacker from
claiming a colleague's address through a weaker route before its owner first signs
in, and what makes a rogue identity provider asserting the same addresses useless.
A bare domain entry admits any federated provider (`google`, `oidc`, `saml`) and
refuses credential sign-in. Matching is exact and IDNA-normalized: a parent entry
does not cover its subdomains, so list those separately.

Auto-join adds a user to the named workspace on **every** sign-in, not only at
signup, so adding a domain later also covers people who already have an account.
The role is `admin`, `member`, or `guest`, defaulting to `guest` when omitted so
that an unstated role cannot grant write access; an unrecognized role is skipped
rather than guessed. An existing membership is never modified, so a role an
administrator lowered by hand is not restored at the next sign-in and a deactivated
member is not silently reactivated.

A pending invitation to the same workspace, sent by somebody who is an admin of it,
decides the role instead of the configured one, higher or lower. An invitation sent
by a member, where members may invite, does not. For an account whose email is not
verified an invitation can only lower the role.
An expired, declined or withdrawn invitation changes nothing.

Auto-join only applies to domains that `SSO_ENFORCED_DOMAINS` pins. Membership is
granted on the strength of an email domain, so that domain must first belong to a
designated provider; without the pin, any other enabled sign-in method would become
a route into the workspace.

Project auto-join uses the project **identifier** — the short code shown on its work
items — rather than a uuid, because that is what an operator has in front of them.
It requires the matching workspace entry: a project membership without a workspace
membership is a state the rest of the model does not expect, so an entry whose
workspace the user has not joined is skipped rather than manufacturing the workspace
seat. Archived projects are skipped, and as with workspaces an existing membership is
never modified. The project role is never higher than the role held in the workspace.

```
SSO_ENFORCED_DOMAINS=corp.com=google
SSO_AUTO_JOIN_WORKSPACES=corp.com=engineering:member
SSO_AUTO_JOIN_PROJECTS=corp.com=engineering/PLAT:member
```

Both settings are editable in the administration UI under
**Authentication → Domain policy**.

Note that Google's `hd` claim is tenant-wide. Workspace mode admits every account in
an allowed hosted domain; Google issues no organizational-unit or group claim, so
finer restriction is not available from the token.

### Google

| Setting                    | Required          | Meaning                                                                                       |
| -------------------------- | ----------------- | --------------------------------------------------------------------------------------------- |
| `GOOGLE_CLIENT_ID`         | Yes               | OAuth client audience accepted by Hangar                                                      |
| `GOOGLE_CLIENT_SECRET`     | Yes               | OAuth client credential; keep in the deployment secret                                        |
| `GOOGLE_AUTH_MODE`         | Yes               | `generic` permits any validated Google account; `workspace` requires an allowed hosted domain |
| `GOOGLE_WORKSPACE_DOMAINS` | In workspace mode | Comma-separated, normalized Google Workspace hosted domains                                   |
| `ENABLE_GOOGLE_SYNC`       | No                | Synchronizes non-binding profile data for existing users                                      |
| `GOOGLE_AUTO_REDIRECT`     | No                | `1` starts Google OAuth automatically when Google is the only enabled login method            |

Workspace mode validates the signed Google `hd` claim. A matching email suffix is
not sufficient. Configure every intended tenant explicitly before switching from
`generic` to `workspace`.

### An invitation is retired once the membership it offered exists

Invitations are consumed when accepted through the emailed link. Someone invited
by address who signs in through the provider instead never accepts one — auto-join
adds the membership directly — so the invitation stayed outstanding and the person
appeared under Members and Pending Invites at the same time.

The invitation is now retired on sign-in whenever the account is already an active
member of the workspace it names, and recorded as consumed rather than deleted so
what happened to it stays legible.

This is not only tidiness. An unaccepted invitation remains usable until it
expires, so once the person is removed from the workspace it is a way back in that
nobody granted. A membership that has been deactivated does **not** retire an
invitation, because that is exactly the case where someone may need to be let back
in deliberately.

### Onboarding is skipped when it would ask nothing

Where attribute sync is enabled, the provider supplies the name, display name and
picture, and the onboarding profile step has nothing left to collect — its fields
render read-only and the avatar upload is not offered. Combined with a workspace
granted by auto-join, there is no question left to answer.

The sign-in workflow therefore marks such an account onboarded outright, rather
than settling the individual steps and leaving the application to work it out.
The distinction matters: the application routes on `is_onboarded`, so settling
only the step flags still sent the person to the onboarding screens, which
rendered their first page and navigated away once loaded — a visible flash of a
form they were never meant to fill in.

Accounts whose provider has sync switched off still see the step, because it
still has a job: nobody else supplies their name. Being federated is not the
question; whether the provider writes the profile is.

### A federated account does not own its address

An account with any federated identity cannot change its email address, and is
refused both when requesting a verification code and when submitting one.

The refusal is not about sign-in. The binding is a digest over provider, issuer,
subject format and subject; email takes no part in it, so a changed address would
not stop the account signing in — which is the reason it has to be refused rather
than left to fail on its own. The address is what policy reads:
`SSO_ENFORCED_DOMAINS` pins a domain to a provider, and auto-join grants
workspaces by domain. Proving control of an unrelated mailbox would otherwise let
an account keep the identity that admitted it while moving out from under the
policy that governs it, or into one that would grant it more.

Accounts that sign in with a password are unaffected.

#### Secrets are write-only

`GOOGLE_CLIENT_SECRET` and every other encrypted setting is stored but never read
back: the configuration API returns an empty value for it and reports only
whether one is set. God Mode shows the field empty for that reason, not because
the secret is missing.

Leaving it empty when saving **keeps the stored secret**. That is how any other
setting on the page — the sign-in mode, the allowed domains, the automatic
redirect — can be changed without fetching the credential again. To replace a
secret, type the new one; to remove a provider, disable it rather than blanking
its secret.

The field is still required the first time, while nothing is stored, so a
provider cannot be enabled without one.

The same holds for every secret God Mode edits: the OAuth and OIDC client
secrets, the SMTP password and the AI provider's API key. A secret field always
opens empty, with "Leave blank to keep the current secret" (or password) as its
placeholder once one is stored, and is emptied again after a successful save;
the form never takes a value from the server's answer. The SMTP password is
never required, since SMTP authentication is optional. Since the God Mode
redesign on the upstream component library (Propel), the OAuth, OIDC and SAML
pages share one form; the rule lives in its hook and is checked by
`apps/admin/tests/secret-field-contract.test.mjs`.

#### Automatically start Google sign-in

`GOOGLE_AUTO_REDIRECT` defaults to `0` and is also editable under
**Authentication → Google**. Even when set to `1`, Hangar shows the normal method
chooser if password, magic code, GitHub, GitLab, Gitea, OIDC, or SAML login is
enabled. OAuth errors and an explicit sign-out also stop the automatic redirect
and leave the Google button available, so a person can retry or choose another
Google account. The setting applies to the main application only; public Space
authentication is unchanged.

### The provider switch decides sign-in

A sign-in provider accepts sign-ins only while its switch under
**Authentication** in God Mode is on: `IS_GOOGLE_ENABLED`, `IS_GITHUB_ENABLED`,
`IS_GITLAB_ENABLED`, `IS_GITEA_ENABLED`, `IS_OIDC_ENABLED` or `IS_SAML_ENABLED`
must be `1`. Stored credentials alone do not make a provider usable. With the
switch off, the start URL and the callback, for the main application and for
public Spaces, redirect with the provider's `*_NOT_CONFIGURED` error, including
a callback for a sign-in that began before the switch was turned off. Switching
a provider off therefore stops new sign-ins at once while its credentials stay
stored for later. Existing sessions are not ended. The SAML service-provider
metadata stays available while SAML is off, so the identity provider can be set
up before sign-in is enabled.

The switches default to `0`. With the default `SKIP_ENV_VAR=1`, the instance
reads them from the database. `configure_instance` copies an `IS_*_ENABLED`
environment variable into the database only when the key does not exist yet,
which happens at the first boot of a new instance. On an existing instance the
stored value wins, and setting or changing the environment variable later has no
effect. Turn the provider on under **Authentication** in God Mode instead. The
environment variable is read directly only when `SKIP_ENV_VAR=0`.

> **Warning: upgrading to 0.9.8.** Since 0.9.8 GitHub, GitLab and Gitea also
> follow this rule. An instance that has a provider's credentials stored but
> never switched that provider on in God Mode stops accepting its sign-ins after
> the upgrade, until an administrator switches it on under **Authentication**.
> The sign-in screens already hid such a provider, so only links that call its
> start URL directly were still working. Before upgrading, open God Mode →
> **Authentication** and check each provider your users sign in with. A
> provider shown as off with credentials filled in is affected: switch it on
> there, before or right after the upgrade.

### Self-hosted provider egress policy (Gitea, GitLab)

`GITEA_HOST` and `GITLAB_HOST` must be HTTPS origins in production. Every outbound
authentication request — token exchange, profile lookup, and for OIDC also discovery
and JWKS — resolves the destination once, rejects any answer that is not a public
address, pins the connection to a validated address, and re-checks the connected
peer against it. That last check is what defeats DNS rebinding: a hostname that
re-resolves to an internal address between validation and connection is refused at
the socket. Redirects are not followed, response bodies are capped, and every
request carries a deadline. The OAuth client secret and bearer token therefore
cannot be redirected to an administrator-selected internal service.

For an intentionally private deployment, the operator must name it explicitly in the
deployment environment:

| Setting                                        | Meaning                              |
| ---------------------------------------------- | ------------------------------------ |
| `GITEA_ALLOWED_HOSTS` / `GITLAB_ALLOWED_HOSTS` | Comma-separated normalized DNS names |
| `GITEA_ALLOWED_IPS` / `GITLAB_ALLOWED_IPS`     | Comma-separated addresses or CIDRs   |

**These allowlists are environment-only by design and cannot be set from the
administration UI**, even when the instance otherwise reads its configuration from
the database. They permit credential-bearing outbound requests to reach private
addresses, so they belong to whoever controls the deployment rather than to anyone
holding administrator access to the panel; the configuration API rejects attempts to
set them with `400`. Changing `GITEA_HOST` or `GITLAB_HOST` in the administration UI
cannot expand the network boundary on its own. The administration UI shows this
explanation on the Gitea and GitLab pages so the constraint is discoverable at the
point of use.

Allowlisting only widens which addresses are acceptable. Address pinning and the
connected-peer check still apply to an allowlisted destination. Keep exceptions
narrow and restart the API after changing them.

### OpenID Connect

| Setting              | Required | Meaning                                                             |
| -------------------- | -------- | ------------------------------------------------------------------- |
| `IS_OIDC_ENABLED`    | Yes      | Enables the provider after configuration and migration are complete |
| `OIDC_ISSUER`        | Yes      | Exact issuer used for discovery and identity binding                |
| `OIDC_CLIENT_ID`     | Yes      | Required token audience                                             |
| `OIDC_CLIENT_SECRET` | Yes      | Client credential; keep in the deployment secret                    |
| `OIDC_PROVIDER_NAME` | No       | User-facing label; defaults to `OIDC`                               |

The discovery document is cached for up to 15 minutes, also across a restart of the
API. To use a changed one at once, run
`python manage.py clear_cache --key ext:oidc:discovery:<issuer>` in an API container.

OIDC discovery, token, JWKS, and userinfo calls require certificate-verified TLS
1.3, public destinations, DNS-to-connection pinning, bounded responses, and no
redirects. The ID token must contain the expected issuer, audience, subject,
expiry, issue time, and nonce. Userinfo, when needed, must return the same subject.
The removed `OIDC_ALLOW_UNVERIFIED_EMAIL` setting is not supported.

### SAML 2.0

| Setting                | Required          | Meaning                                                             |
| ---------------------- | ----------------- | ------------------------------------------------------------------- |
| `IS_SAML_ENABLED`      | Yes               | Enables the provider after configuration and migration are complete |
| `SAML_IDP_ENTITY_ID`   | Yes               | Exact issuer and identity-binding scope                             |
| `SAML_IDP_SSO_URL`     | Yes               | HTTPS HTTP-Redirect SSO endpoint                                    |
| `SAML_IDP_CERTIFICATE` | Yes               | IdP assertion-signing certificate in PEM form                       |
| `SAML_PROVIDER_NAME`   | No                | User-facing label; defaults to `SAML`                               |
| `SAML_ATTR_SUBJECT`    | Recommended       | Stable, persistent subject attribute; NameID is used when empty     |
| `SAML_ATTR_EMAIL`      | Provider-specific | Email attribute override                                            |
| `SAML_ATTR_FIRST_NAME` | No                | Given-name attribute override                                       |
| `SAML_ATTR_LAST_NAME`  | No                | Family-name attribute override                                      |

Changing the IdP entity ID, OIDC issuer, or SAML subject mapping creates a new
identity namespace. Treat such a change as a migration, not ordinary profile
configuration.

## Pinning an existing domain to Google

An instance that already has accounts at the domain has two populations, and they
behave differently on the first Google sign-in after the cutover:

| Existing account                        | First Google sign-in                                    |
| --------------------------------------- | ------------------------------------------------------- |
| Has signed in with Google before        | Adopted automatically; same user id, memberships intact |
| Only ever used a password or magic link | Refused with `SSO_ACCOUNT_LINK_REQUIRED` until linked   |

The second case is a lockout, not a corner case: the address is already held by an
unlinked user, and the refusal is deliberate — silently binding a Google subject to
an existing local account is exactly the takeover the design prevents. Plan for it
before enabling `SSO_ENFORCED_DOMAINS`, because that setting removes the password
and magic-link fallback those users still depend on.

### Find out which accounts need work

The administration panel has no user list, so use the read-only audit command.
It never writes and is safe against production:

```bash
python manage.py audit_user_identities --domain corp.com --provider google
```

```
EMAIL                  STATUS         PASSWORD  SIGN-IN RECORDS
adoptable@corp.com     adoptable      no        google
bound@corp.com         federated      no        google:https://accounts.google.com
escaped@corp.com       federated      yes!      google:https://accounts.google.com
passwordonly@corp.com  needs-import   yes       -

adoptable=1  federated=2  needs-import=1

1 federated account(s) still hold a usable Hangar password (marked 'yes!'). ...

1 account(s) would be refused after pinning this domain to 'google'. ...
```

`PASSWORD` is `yes` only for a password the account can actually sign in with:
an account the provider created has an unusable one, and an automatically set
password is a random value nobody was told.

| Status         | Meaning at cutover                                                          |
| -------------- | --------------------------------------------------------------------------- |
| `federated`    | Already bound to the provider; nothing to do                                |
| `adoptable`    | Has a prior OAuth account for it; adopted on the next sign-in               |
| `needs-import` | Nothing links it to the provider; **refused** until its subject is imported |

`--provider` is what makes the distinction meaningful: an account bound to a
different provider still counts as `needs-import` when the domain is being pinned
to Google. Add `--csv` to produce a starting point for the import file, and
`--include-inactive` to see deactivated accounts, which are hidden by default.

Omit `--provider` for a general view of how everyone signs in today.

### Federated accounts that still hold a password

An account bound to an identity provider has no Hangar password and cannot
obtain one: changing a password and setting a first one are refused for it
(`PASSWORD_MANAGED_BY_IDENTITY_PROVIDER`), no reset link is sent to it, and a
reset link for it gets the same answer as a bad link (`INVALID_PASSWORD_TOKEN`).
The forgot-password form answers as it does for any other address, so neither
step reveals which accounts are federated. A local password would sign in without
the provider, so its second factor, lockout and deprovisioning would no longer be
the only way in.

Those refusals do not remove a password an account already holds — one it had
before its identity was linked, or one obtained before the refusals existed
(Hangar 0.1.3 and earlier allowed setting one, and a reset link worked for these
accounts). Password sign-in for such an account is unchanged, so find them and
decide:

```bash
python manage.py audit_user_identities --federated-with-password
```

The report lists only accounts bound to a provider that hold a usable password
(`yes!` in the table, `federated_with_password=True` with `--csv`). Unless an
account is meant to keep a password alongside its provider, clear it:

```bash
python manage.py shell -c "from plane.db.models import User; \
u = User.objects.get(email='escaped@corp.com'); \
u.set_unusable_password(); u.is_password_autoset = True; u.save()"
```

The person then signs in through the provider as usual. Run the audit after
upgrading, and again before pinning a domain with `SSO_ENFORCED_DOMAINS`.

### Order of operations

Pin the domain **last**. Until that step, everyone keeps their existing sign-in
method, so a mistake is recoverable.

1. Configure Google and enable it, with `GOOGLE_AUTH_MODE=workspace` and the domain
   in `GOOGLE_WORKSPACE_DOMAINS`. Leave `SSO_ENFORCED_DOMAINS` empty for now.
2. Have each account in the `auto` group sign in with Google once. Confirm the user
   id and workspace memberships are unchanged.
3. For each account marked `NEEDS IMPORT`, collect its Google subject. In the Google
   Admin SDK this is the `id` field of `directory.users.get`; it is the same value
   Google puts in the `sub` claim. Build the CSV with an empty `subject_format`:

   ```csv
   user_id,email,subject,subject_format
   5e9158cd-7b35-46fb-a249-a27786bca342,person@corp.com,104729...,
   ```

4. Import with `--dry-run` first, review the report, then import for real:

   ```bash
   python manage.py import_federated_identities \
     --provider google \
     --issuer https://accounts.google.com \
     --file /secure/google-mapping.csv \
     --report /secure/google-mapping-report.json \
     --dry-run
   ```

   The issuer must be exactly `https://accounts.google.com`.

5. Have those accounts sign in with Google and confirm success.
6. Only now set `SSO_ENFORCED_DOMAINS=corp.com=google`. From this point the domain
   accepts Google alone; password and magic-link sign-in are refused for it.
7. Optionally set `SSO_AUTO_JOIN_WORKSPACES` so new colleagues land in a workspace
   instead of an empty account.

### What happens to someone auto-join admits

Auto-join adds a workspace membership directly. It creates no invitation, which
matters because the onboarding screens ask "do you have an invitation?" rather
than "do you belong anywhere?".

So the sign-in that grants a seat also settles the workspace steps of that
person's onboarding and records the workspace as their last one. Without it they
would arrive at "create a workspace" holding a membership they could not see —
and on an instance that restricts workspace creation, at a screen with no way
forward.

The profile step is deliberately left open: it collects a display name, which
nobody else can supply.

### Letting a provider own names and avatars

`ENABLE_GOOGLE_SYNC` and its siblings make the provider authoritative for a
person's display name and picture: they are rewritten at **every** sign-in, and
an avatar someone uploaded is deleted from storage in the process.

That is a reasonable choice for a directory-managed organisation and a
destructive one if it is switched on without knowing. Two consequences worth
stating before enabling it:

- anything people set in Hangar is replaced at their next login, without notice;
- uploaded avatars are removed, not merely hidden.

While it is on, the onboarding profile step shows those fields as managed and
does not offer to change them, because a change there would not survive the next
sign-in. The avatar control is hidden rather than disabled, since offering it
would be offering to lose the file. The instance reports which providers are in
this state, so clients do not have to guess.

Sign-in methods are also no longer offered where they cannot work: on an instance
with password sign-in disabled, onboarding stops proposing that people set one,
and it never proposes one to an account bound to a provider, which cannot have
one.

### Authorising a link when you only have email addresses

Sign-in matches an account by binding key — a hash over provider, issuer,
subject format and subject — and the email address is **not** part of it. An
account that predates SSO therefore cannot be found by a provider assertion, and
its holder meets `SSO_ACCOUNT_LINK_REQUIRED` at every attempt.

The precise repair is a CSV import of each person's subject, which for Google
means exporting the `sub` claim from the Admin SDK. Where that is not available,
**God Mode → Authentication → Import identities** also accepts a pasted list of
addresses. Nothing is linked at that moment: the entry records that the next
assertion from a named issuer for that address may bind whatever subject it
carries, so the subject comes from the assertion rather than being guessed.

This is a deliberate relaxation of the rule that an address never links an
account, and it is narrow only because of what is required alongside it. All of
it is checked at sign-in:

1. an administrator authorised **that exact address for that exact issuer**, and
   the authorisation is neither spent nor expired;
2. the address's **domain is pinned to that provider** — so the identity provider
   is the authority for the domain, rather than whoever typed the address. An
   unpinned domain is refused however it was authorised;
3. the provider asserted the address as **verified**, which the ordinary sign-in
   path already requires;
4. the account has **no identity at that issuer** already.

Authorisations are single-use and expire after fourteen days, so a list nobody
acted on stops being a way in. Creating them takes the console's second factor
and the administrator's password at the point of use, and every link that
actually happens writes an immutable record naming who authorised it, when, and
which subject was ultimately bound — because from the outside, an authorised
link and an account takeover look the same, and the record is the difference.

### Keeping administrative access

Pinning a domain removes password and magic-link sign-in for it, so decide in
advance how an administrator gets in if the identity provider is unavailable.

**The God Mode console is the recovery path.** It authenticates against the
password directly rather than through the provider adapters, so pinning a domain
cannot lock an instance administrator out of it — including an administrator
whose own address is in the pinned domain. Since `v0.1.0-rc.30` the console also
requires a WebAuthn second factor, so the credential that recovers the instance
is a password **and** a registered security key, not a password alone.

Keeping an application account in an unpinned domain is possible — the policy
governs only the domains it lists — but it is not what this deployment relies on.
Each such account is a password-authenticated way into a domain that pinning was
supposed to close, so the smaller surface is to have none and recover through the
console.

#### What the console can and cannot do

Know this before you need it, because the boundary is not obvious.

The console **restores the ability to sign in**. From it you can clear
`SSO_ENFORCED_DOMAINS`, disable a provider, review which accounts exist and how
they authenticate, and import missing identity bindings.

One consequence deserves stating plainly: accounts created through SSO have no
usable password (`is_password_autoset`), so clearing the pin does not let them
sign in with one. Their route back is the magic link, which arrives by email —
**working email delivery is therefore part of the recovery plan**, not a
convenience. Verify it before you pin a domain, not during an incident.

The console **does not give access to workspace content**. It administers the
instance; it is not a way into a project. While the identity provider is
unavailable and the domain is still pinned, nobody works in the application. That
is the accepted trade-off of recovering through the console alone: a smaller
attack surface in exchange for a slower recovery, in which restoring sign-in is
the first step rather than an alternative to having a standing back door.

### If someone is locked out afterwards

Their account still exists and nothing has been reassigned. Import the missing
subject as in step 3, or temporarily clear `SSO_ENFORCED_DOMAINS` to restore the
previous sign-in methods while sorting it out. Do not resolve it by deleting and
recreating the account: a new user id loses their memberships and history.

## Upgrade and migration procedure

### 1. Prepare recovery and evidence

1. Back up PostgreSQL and verify that the restore procedure works.
2. Confirm a local administrator can sign in without the provider being changed.
3. Export the authoritative provider-to-user mapping from the IdP. Record the
   exact issuer/entity ID, subject, SAML subject format, local user UUID, and email.
4. Disable the provider or schedule a maintenance window so identities cannot race
   the import.

The schema migration automatically backfills existing Google `Account` rows using
Google's canonical issuer. An existing OIDC account may be linked on first login
only when its legacy provider identifier matches the exact issuer/subject pair.
Existing SAML users require an authoritative mapping import. Prefer an explicit
import for every non-Google cohort during a controlled upgrade.

### 2. Apply migrations with SSO disabled

Deploy the application and run the normal migration job. Confirm the following
migrations complete:

- `db.0124_federated_sso_identity`; and
- `license.0008_secure_sso_configuration`.

Do not enable a provider if migration output reports a conflicting Google binding.
Investigate the duplicate ownership and restore from backup if the migration did
not complete atomically.

### 3. Build the import CSV

The file must be UTF-8 CSV with `subject`, `subject_format`, and at least one of
`user_id` or `email`. Supplying both local identifiers makes accidental matches
less likely.

```csv
user_id,email,subject,subject_format
5e9158cd-7b35-46fb-a249-a27786bca342,alex@example.com,00u123456789,
```

For SAML, use the exact configured representation:

```csv
user_id,email,subject,subject_format
5e9158cd-7b35-46fb-a249-a27786bca342,alex@example.com,employee-0042,attribute:employeeId
```

Keep the source file outside Git. It contains account-linkage data and may be
personal data under the operator's policy.

### 4. Validate and import

Run the command inside an API image with the same database configuration as the
deployment. Start with `--dry-run` and write the JSON report to a protected path:

```bash
python manage.py import_federated_identities \
  --provider oidc \
  --issuer https://idp.example.com \
  --file /secure/idp-mapping.csv \
  --report /secure/idp-mapping-report.json \
  --dry-run
```

Review every count and error. The command rejects duplicate subjects, missing
users, invalid rows, and bindings owned by another user. It makes no database
changes during a dry run.

Remove `--dry-run` only after review:

```bash
python manage.py import_federated_identities \
  --provider oidc \
  --issuer https://idp.example.com \
  --file /secure/idp-mapping.csv \
  --report /secure/idp-mapping-report.json
```

The import is atomic. It writes an append-only audit record containing the input
SHA-256 digest, source filename, row counts, and bounded report. It does not retain
the CSV itself.

### Importing from the admin console instead

The same import is available at **Authentication → Identity import** in the God
Mode console, for operators without shell access to the API image. Both entry
points call the same validation (`plane/ext/services/federated_import.py`), so
they refuse identical files — a second set of rules for the console is exactly
how the weaker path becomes the way in.

The console flow is deliberately more demanding than the CLI, because it is
reachable over the network:

1. Upload the CSV and choose the provider. The issuer is pre-filled from the
   configured provider — `https://accounts.google.com` for Google, `OIDC_ISSUER`
   or `SAML_IDP_ENTITY_ID` for the others — and the console says so when you
   change it away from that value. It stays editable, because mappings are
   normally imported _before_ the provider is enabled. Nothing is written at
   this step.

   An issuer that no sign-in ever asserts is the quiet failure worth guarding
   against: the identities are created correctly, the import reports success,
   and no sign-in will ever match them.

2. Review the preview: one line per row, saying which account each subject will
   be linked to, and whether it is already linked.
3. Confirm by uploading the same file again together with the grant from step 2
   **and your password**. The console session already proved a security key;
   the password proves who is at the keyboard for an action nobody else
   reviews.

The grant is signed, expires after 15 minutes, and carries the file's SHA-256
digest and the admin it was issued to. A confirmation presenting a different
file, or another admin's grant, is refused — so the file that is applied is
provably the file that was reviewed. The server never stores the upload between
the two steps.

The console applies a 5 MiB limit. A directory export larger than that belongs
in the CLI, which streams from disk.

### What both paths refuse

Validation is all-or-nothing: one bad row rejects the whole file, so no partial
import has to be reconciled afterwards.

| Code                            | Meaning                                               |
| ------------------------------- | ----------------------------------------------------- |
| `INVALID_SUBJECT`               | Missing subject, or missing `subject_format` for SAML |
| `DUPLICATE_SUBJECT`             | The same subject appears twice in the file            |
| `USER_IDENTIFIER_REQUIRED`      | The row names neither `user_id` nor `email`           |
| `USER_NOT_FOUND`                | No account matches the row                            |
| `BINDING_OWNED_BY_ANOTHER_USER` | That subject already signs in as a different account  |
| `ACCOUNT_ALREADY_FEDERATED`     | The account already has an identity at this issuer    |

`ACCOUNT_ALREADY_FEDERATED` is the one worth understanding. Sign-in resolves an
identity by its binding key and logs in whoever it names, and nothing constrains
`(user, provider, issuer)` — so a second identity at one issuer does not replace
how that account signs in, it **adds an independent second way in** while the
original keeps working. The account owner would observe nothing. The check
covers both a conflict against the database and two rows in one file pointing at
the same account.

Re-importing an identical file remains a no-op: an identity that already matches
the row exactly is not a conflict with itself, and re-runs are counted as
`existing_count` rather than refused.

Refusals that reject the file as a whole — an unreadable encoding, a missing
column, an expired or mismatched console grant, a conflict that appeared between
preview and confirm — carry a code, and the wording shown to the operator is
looked up from a fixed table. The refusal is never rendered from the exception
that raised it, so a chained cause cannot carry library internals into an HTTP
response or a command's output.

### 5. Enable and verify

1. Enable only the migrated provider.
2. Sign in with a controlled existing user and confirm the original Hangar user ID,
   workspace memberships, and permissions are unchanged.
3. Change a test user's provider email, if supported, and confirm the same subject
   still reaches the same Hangar account.
4. Attempt a sign-in whose verified email belongs to a local user but whose subject
   is unbound; confirm it is rejected rather than linked.
5. For Google workspace mode, test one allowed and one disallowed hosted domain.
6. For SAML, replay a captured assertion in a test environment and confirm the
   second use is rejected.
7. Review authentication logs without collecting assertions, tokens, cookies, or
   client secrets.

Keep local recovery access until representative users have completed the flow.

### What a refused person sees

Refusals reach the browser as a numeric code, which the web app turns into a
message. **A code the web app does not know renders nothing at all** — no banner,
just a bounce back to the sign-in page with the number in the URL. That is how
`SSO_ACCOUNT_LINK_REQUIRED` behaved until `rc.33`: the API refused for a reason
an administrator could resolve, and the person was told nothing.

Each federated refusal now explains itself and names the code to quote, because
none of them is something the person can fix alone:

| Code                                  | Means                                                        |
| ------------------------------------- | ------------------------------------------------------------ |
| `SSO_ACCOUNT_LINK_REQUIRED`           | an account with that address exists but is not linked to SSO |
| `OAUTH_PROVIDER_UNVERIFIED_EMAIL`     | the provider did not confirm the address                     |
| `SSO_PROVIDER_NOT_ALLOWED_FOR_DOMAIN` | the domain is pinned to a different method                   |
| `GOOGLE_WORKSPACE_TENANT_NOT_ALLOWED` | the Google account is outside the allowed Workspace domains  |
| `FEDERATED_IDENTITY_CONFLICT`         | that identity already belongs to another account             |
| `FEDERATED_IDENTITY_INVALID`          | the provider did not send enough to identify the person      |

A test compares the API's codes against the web app's by number, so a new one
cannot ship silent again.

### Diagnosing a provider error

Sign-in answers one error code for every transport failure, on purpose — it must
not become a way to probe the deployment from outside. The detail goes to the API
log instead, at `WARNING`, naming the stage, the exception type and its message:

```
Token exchange failed for google: ConnectionError (connection refused)
```

When the provider answered and refused, its own words are included. OAuth 2.0
defines `error` and `error_description` for this, and they name the problem
exactly:

```
Token exchange failed for google: HTTPError (Provider returned HTTP 400
(invalid_client: The OAuth client was not found.))
```

`invalid_client` means the client id or secret is wrong, `redirect_uri_mismatch`
means the callback URL registered with the provider does not match the one this
instance sends, and `invalid_grant` means the authorization code was already
used or has expired. Only those two fields are repeated, both truncated.

Each record carries `refused_by_egress_policy`, which is the field to look at
first because it decides who has to act:

One refusal is worth naming, because it looked like a provider fault and was
ours. Until `rc.32`, a host answering with more addresses than the transport
intended to try was refused outright. `www.googleapis.com` answers with eight A
and eight AAAA records, so Google's userinfo and JWKS endpoints were rejected
before any connection — after the token exchange had already succeeded, which
made it look as though Google had failed. Every resolved address is still
checked, so a reply mixing public and private addresses is refused as a whole;
only how many are carried forward to connect with is capped.

- **`true`** — the destination was refused by this instance's own outbound
  policy, before anything left the network. Usual causes are a provider host
  resolving to a private address (split-horizon DNS), a deployment that requires
  an outbound proxy, or a TLS-intercepting middlebox whose certificate the
  container does not trust. All are deployment configuration.
- **`false`** — the request left and the provider did not answer usefully.

The request body and headers are never logged: the body carries the client secret
and the authorization code, and the headers carry the access token.

## Failure handling and rollback

| Symptom                       | Meaning                                                                                  | Action                                                                                         |
| ----------------------------- | ---------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `SSO_ACCOUNT_LINK_REQUIRED`   | The asserted email belongs to an existing user, but the immutable identity is not linked | Disable the provider for that cohort and perform an authoritative CSV import                   |
| `FEDERATED_IDENTITY_CONFLICT` | The subject is already owned, identity fields changed, or a concurrent bind won          | Stop rollout; compare issuer, subject, and target user against the IdP export and import audit |
| `FEDERATED_IDENTITY_INVALID`  | Required identity fields or verified-email evidence are absent                           | Correct the IdP claims/configuration; do not bypass validation                                 |
| Google tenant rejected        | Workspace mode is active and the signed `hd` claim is not allowed                        | Correct the allowlist or the IdP tenant assignment                                             |
| SAML response rejected        | Signature, correlation, issuer, audience, timing, subject, or replay validation failed   | Inspect IdP/SP metadata and clocks; do not weaken validation                                   |

To stop a rollout, disable the affected provider and retain the identity rows. Do
not delete, edit, or reassign bindings to make a login succeed. Correct the IdP or
import mapping, test again, and then re-enable the provider.

Once federated identities have been used, do not reverse the schema migrations as
a normal rollback: doing so removes identity and import-audit data. Roll back the
application with the provider disabled only when the older code is compatible with
the migrated schema. Otherwise restore the pre-upgrade database backup and reconcile
any user or invitation changes made after that backup.

## Maintainer verification

The contract and unit suites cover Google token validation and tenant policy,
OIDC issuer/subject and verified-email behavior, SAML assertion validation and
replay protection, immutable/conflicting bindings, invitation lifecycle, import
validation, import idempotency, and transactional rollback. Run the repository's
documented API test workflow before release; do not substitute a provider smoke
test for those invariants.
