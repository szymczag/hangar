# Authorization model and its boundaries

How Hangar decides who may see and change what, which boundaries exist, and how
they are kept from eroding. Written for people changing access-controlled code
or reviewing such a change.

## The boundaries

Four, from outermost to innermost. A defect at any level is only visible if you
test at that level, which is why the probes described below use distinct
personas rather than one "unauthorised" caller.

| Boundary | Question                                                            | Typical failure                                    |
| -------- | ------------------------------------------------------------------- | -------------------------------------------------- |
| Instance | Does this person have an account at all?                            | an unauthenticated route                           |
| Tenant   | May they act on **this workspace**?                                 | a queryset filtered by id but not workspace        |
| Project  | May they act on **this project** inside a workspace they belong to? | a check that stops at workspace membership         |
| Role     | May they perform **this operation** on it?                          | a decorator admitting a role that should not write |

The project boundary is the one most often missed. Every caller in that scenario
legitimately belongs to the workspace, so the request looks ordinary and the
common workspace-level check passes.

## Six enforcement mechanisms

Authorization is not expressed one way. A change to access control has to
identify which of these the endpoint uses, because they fail differently:

1. **`permission_classes`** — DRF classes such as `ProjectEntityPermission`.
2. **`@allow_permission`** — role decorator, `level="PROJECT"` by default.
3. **Membership filtering in the queryset** — no explicit gate; the filter _is_
   the gate.
4. **Service-layer checks** — the view delegates, e.g. `resolve_for_admin(actor=…)`.
5. **Self-scoping** — the record is keyed to `request.user`, so identity is the
   scope.
6. **Helper functions** — e.g. `user_has_issue_permission`, `can_read_file_asset`.

Mechanism 3 is the dangerous one: a missing `.filter()` is indistinguishable
from correct code by reading.

### Permission classes branch on HTTP method, not on operation

`ProjectBasePermission` answers `POST` from a branch written for _creating_ a
project, which deliberately ignores `project_id` because no project exists yet.
Any other `POST` endpoint using that class inherits a check that never asks
about the target object. This produced a real defect: archiving a project asked
only for a workspace role.

**When adding a `POST` endpoint that acts on an existing object, do not reach
for `ProjectBasePermission`.** Use `ProjectEntityPermission` (membership to
read, `ADMIN`/`MEMBER` to write) or the `@allow_permission` decorator.

### The two APIs disagree unless you make them agree

The same operation exists in the session-authenticated app API
(`plane/app/views/`) and the token-authenticated external API
(`plane/api/views/`), with **separate** permission wiring. A change to one is
not a change to the other. Both defects found in the archive endpoint and in
member listings were divergences of this kind, so when changing an operation's
authorization, check whether the other API exposes it too.

## Caller-supplied identifiers

Filters built from query parameters must be constrained to the workspace in the
URL. Two endpoints appended a caller-supplied `project_ids` to a queryset
without it; one leaked member counts **across tenants**.

```python
# wrong — the caller chooses the scope
ProjectMember.objects.filter(project_id__in=project_ids)

# right — the URL chooses the scope, the caller narrows within it
ProjectMember.objects.filter(workspace__slug=slug, project_id__in=project_ids)
```

The same applies to ids in a request body: a `state_id` or `assignee_id` from
another workspace must be rejected, not trusted because the route was.

## How the boundaries are tested

Three suites, each covering what the previous cannot reach.

| Suite                                | Covers                                                                                                                         |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------ |
| `test_route_authorization_matrix.py` | every workspace-scoped route, non-member persona; plus the standing check that no route lacks a recognised mechanism           |
| `test_horizontal_authorization.py`   | boundaries inside one workspace: member-without-project, guest, project admin, deactivated account, IDOR, self-role escalation |
| `test_authorization_surfaces.py`     | token-authenticated API, published boards, assets by id, analytics                                                             |

Shared setup is in `plane/tests/support/`: `personas.py` builds a workspace with
**two** projects and seven personas, `route_inventory.py` enumerates routes and
classifies them.

### Conventions worth keeping

- **Assert on content, not status codes.** Several routes legitimately answer
  `200` with an empty body to a caller who may see nothing. Each project seeds a
  canary string that exists nowhere else; its presence in a response is the
  leak. A `5xx` is a failure too — a route that crashes has not denied anything.
- **Writes are stricter.** There is no benign empty answer to a write, so a
  `2xx` is always wrong. Row counts are compared before and after, since a `4xx`
  that still mutated something would otherwise pass.
- **Keep a positive control.** `test_a_project_member_can_actually_see_their_project`
  exists so the suite cannot pass against a build that denies everything.
- **Two projects, not one.** With a single project, "member of the project" and
  "member of the workspace" give the same answer everywhere, and a missing
  project filter is invisible.
- **Do not build personas from `plane/tests/factories.py`.** Its member
  factories default to `role=20`, so a persona named "guest" would silently be
  an administrator.
- **`force_authenticate` bypasses the external API's token authentication.** It
  reports acceptances that cannot happen. Probe `/api/v1/` with a real
  `APIToken`.
- **Filter by generated path, not view module.** Some route names are registered
  in both url confs, so `reverse()` can return an `/api/v1/` path for a record
  whose module says `plane.app.views`.
- **Read URL parameters from the whole resolver chain, not the leaf.** Under
  `include()` the workspace `slug` is captured by the parent, so a leaf's own
  `groupindex` reports no parameters for routes such as
  `workspaces/<slug>/runner/installation/`. Because `workspace_scoped()` selects
  on `slug` being present, those routes dropped out of every probe while the
  report still looked complete — fifteen of them, including the external API's
  invitation endpoints. `test_a_route_is_never_scoped_by_less_than_its_url_captures`
  compares each entry's captures against its URL text so this cannot recur at
  any nesting depth.

### Recording a finding without going red

A confirmed defect that is not being fixed in the same change is marked
`@pytest.mark.xfail(strict=True)` with a reason naming the file and line. The
suite stays green, the finding stays visible, and `strict=True` forces whoever
fixes it to remove the marker — a fixed defect makes the test pass, which fails
a strict xfail.

## What a new account starts with

Three instance settings decide the starting preferences of accounts created after
they are set: `INSTANCE_DEFAULT_START_OF_WEEK` (Monday, where upstream uses
Sunday), `INSTANCE_DEFAULT_THEME` (light, where upstream follows the operating
system) and `INSTANCE_DEFAULT_TIMEZONE` (UTC unless the operator names one).

They are **starting values, not rules**. Anyone can change their own afterwards,
and changing the instance setting does not reach back into accounts that already
exist — a preference is not a security boundary, and forcing a theme would take
something away from people who need a particular one without protecting anything.

Applied by a `post_save` signal on `Profile` creation rather than at each of the
five places a profile is made — signup, federated signup, magic link, the admin
console and the redirection path. A sixth would otherwise quietly start on
upstream's defaults, and nobody would notice until somebody complained that the
week begins on Sunday.

Only fields still holding the value the model shipped with are touched, and a
setting that names a weekday or theme that does not exist falls back rather than
producing a row the column would refuse — which would take the signup down with
it.

## No third-party code in the browser

Nothing this application serves loads executable code from a host the instance
does not control. A contract test enforces it across the web sources with an
empty allow-list, so adding an exception is a deliberate edit to that list rather
than an import nobody notices.

Upstream shipped Microsoft Clarity — a session recorder — behind
`VITE_ENABLE_SESSION_RECORDER`. It is removed rather than left switched off. Off
by default is not the same as absent: the code sat one configuration change away
from sending every signed-in person's address, and whatever it chose to record,
to a third party, inside an application whose point is that its contents stay in
the building.

## Forced private visibility

`FORCE_PRIVATE_VISIBILITY`, off by default and set in God Mode, keeps pages and
views to the project they belong to and refuses to publish anything to the
internet. It is a refusal, not a default: the choice is not offered and not
accepted.

`Page.access` is `0` for public and `1` for private. `IssueView.access` is **the
reverse**. Code that takes one "make it private" value and applies it to both
sets the opposite of what it intended for one of them, so the private value for
each is named once, in `plane.utils.visibility_policy`, and a test compares each
against its own model's choices — a renumbering upstream would otherwise turn
that module into a way of publishing things quietly.

`Project.network` is deliberately **not** governed. It decides whether members of
a workspace can discover a project they have not been added to, not whether
outsiders can read it. Forcing it would change how a team navigates without
closing anything that was open, so the choice stays where it is.

Requested values are **overwritten rather than rejected**, so an older client, a
script, or the API used directly produces a private object instead of an error it
will not act on.

Publishing to the internet has no per-object setting to force — a deploy board
either exists and serves or it does not — so it is refused in two places: the
endpoint that creates a board, and `TimezoneMixin.initial()` in `plane.space`,
through which every public request passes. The second is the one that matters:
nine views under `plane.space` filter on `is_disabled` today, and a tenth that
did not would serve exactly what the instance said must not be served.

Turning the policy on also brings existing objects into line, because enforcing
at write time governs only what happens next. Pages and views become private and
published boards are disabled. Boards are disabled rather than
deleted: the row carries the anchor that was handed out, and deleting it would
let the same address be reissued later for unrelated content.

**This part is one-way.** What each object used to be readable by is not
recorded, because a table describing what to re-expose is the opposite of what an
operator turning this on is asking for. Turning the policy back off leaves
everything private until someone opens it again deliberately.

An instance configured through the environment rather than God Mode can bring
existing content into line with `python manage.py enforce_private_visibility`.

## What a published board says about people

A published board is read by anyone who has its link, without an account, so its
API (`plane.space`, `/api/public/anchor/<anchor>/…`) names only the people who
acted on the board in public:

- Someone who commented, voted or reacted appears as `id`, `display_name`,
  `avatar_url` and `is_bot`. The display name and avatar are what the board
  shows; the id lets a signed-in visitor's browser tell its own reactions and
  comments apart. No email, first or last name, raw `avatar` field or role.
- Work items carry no `assignee_ids` and no `created_by`, and there is no member
  roster: `anchor/<anchor>/members/` is gone. The board cannot be grouped by
  assignee or creator (400), filters on `assignees`, `mentions`, `created_by`,
  `logged_by` and `subscriber` are dropped rather than applied, and ordering by an
  assignee's name falls back to the default. Applied, any of them would answer
  "is this user assigned here?" for every id a visitor tries.
- No payload carries `created_by` or `updated_by`: on the board settings that is
  whoever published it, on a comment possibly an admin who edited it.
- A signed-in visitor reads back only the intake items they submitted, and only
  through the board's own intake (any other intake is 404). Those items carry no
  assignees.
- Comments and their reactions are listed only on a work item the board shows
  (not draft, archived or triage), and only such a comment takes a new reaction.
- The vote and reaction lists of a work item (`issues/<id>/votes/` and
  `issues/<id>/reactions/`, signed in) answer only for a work item the board
  shows and only while that feature is on, with the same public actor. A work
  item nobody voted on or reacted to carries `vote_items: []` and
  `reaction_items: []`, never `null`.
- A mention in a description or comment keeps its user id in the stored rich
  text, but nothing on the board resolves it to a name: the board renders
  `@user`, or the viewer's own name for a mention of the viewer.

`test_space_public_member_exposure_app.py` and `test_space_public_reactions_app.py`
pin this (FORK.md, S30). Upstream
Plane publishes the roster, the assignees and the full actor details by design;
a sync keeps Hangar's narrower form.

Turning a project id into its board's anchor is reserved to the project's
members. `/api/public/workspaces/<slug>/projects/<project_id>/anchor/`, which
the Spaces short link `/<workspace>/<project>` uses, answers only an active
member of the project: without a session it is 401, and anyone else, a
workspace admin who is not a member included, gets the 404 of a project that is
not published. The `anchor` field of the workspace project list
(`projects/details/`), of the project detail and of the duplicate response is
null for the same people. The link to share with
anyone else is the board's own, `/issues/<anchor>`. The short link sends a
top-level visitor without a session to sign-in and back, and everything else
to not found. `test_space_project_anchor_lookup_app.py` pins this (FORK.md
row 271).

## API tokens

A token authenticates as its owner and names the workspace it may act in. It is
confined to that workspace in `BaseAPIView.initial()` rather than by a permission
class, because views override `permission_classes` freely and the rule must not
be switchable off by omission.

Creating one requires holding a role in that workspace, at or above
`API_TOKEN_MINIMUM_ROLE` (guest by default, raised in God Mode). The two halves
depend on each other: without the workspace on the token a role requirement means
nothing, because someone who is an administrator of their own workspace would
mint a token that reaches one where they are a guest. That was the behaviour
before — any signed-in account could mint a token, and it reached everywhere its
owner did.

Tokens created before this keep `workspace = NULL` and their previous reach: the
owner's memberships. Nothing revokes them, and raising the threshold does not
either — it governs minting, not tokens already issued.

The threshold is reported to signed-in users on `/api/users/me/instance-config/`, so the application offers
the feature only where creating a token would succeed: the workspace chooser
lists the memberships that qualify, and where none do the offer is withdrawn with
the reason rather than accepting a form and refusing it on save. Existing tokens
stay listed and revocable regardless — someone below the threshold can still see
and revoke what they already hold.

This is presentation, not enforcement. `ApiTokenEndpoint` decides, and it decides
the same way whatever the interface showed. The threshold is read from one place,
`plane.utils.api_token_policy`, precisely so the offer and the refusal cannot
drift apart; a drifting copy would either hide a feature that works or offer one
that does not.

A route with no workspace slug in its path is not confined by this, since there
is nothing to compare against. Every such route under `/api/v1/` today addresses
the caller's own record — their profile and their own uploads — where a scoped
token acting as its owner is correct. That is an assumption about the route
table, so `test_api_token_workspace_scope.py` asserts the set has not grown into
anything workspace-bound.

The secret is returned **only** when the token is created. Reads and renames
answer with `APITokenReadSerializer`, which excludes it.

## Email addresses in API responses

Every field of a v1 API (`/api/v1/`) response that holds a person's email
address (a user's `email`, a member's `email`, an invitation's `email`, an
intake item's `source_email`) is returned only to a caller who is an active
member of the URL's workspace with a role above guest. A caller always gets
their own address. The rule is applied when a serializer renders, in
`plane.api.serializers.base.BaseSerializer`, so it covers every `expand=` path
and every view, and `plane.api.email_visibility` holds the decision. Rendering
outside a v1 request shows no address except the current user's own unless the
code opens `trusted_email_scope()`. Webhook payloads include member email
addresses because only workspace admins can configure webhooks.
`test_v1_user_email_scope.py`, `test_expand_email_guest_scope.py` and
`test_member_email_guest_scope.py` pin this.

## Workspace invitations

Inviting someone to a workspace, changing a pending invitation's role and
withdrawing one are a workspace admin's acts. `WorkSpaceAdminPermission`, which
the app endpoints used, admits members as well as admins despite its name, so
before this any member could invite, re-role any pending invitation and withdraw
one an admin had sent. The endpoints under `/api/workspaces/<slug>/invitations/`
(list, create, read, change, withdraw, resend, and `policy/`) now carry
`WorkspaceInvitePermission` (`plane/app/permissions/workspace_invite.py`):

| Caller | `ALLOW_MEMBERS_TO_INVITE` off | `ALLOW_MEMBERS_TO_INVITE=1`                                                                               |
| ------ | ----------------------------- | --------------------------------------------------------------------------------------------------------- |
| Admin  | everything                    | everything                                                                                                |
| Member | `403` on every route          | list and read only their own; invite at most at their own role; change, withdraw or resend only their own |
| Guest  | `403`                         | `403`                                                                                                     |

"Their own" is the invitation's `created_by`. The view's queryset drops every
other invitation for a non-admin, so someone else's answers `404` on read, change
and withdraw alike, and the list carries no other join links. An invitation with
no recorded sender is left to admins. Whoever may invite may also invite an address
whose earlier invitation expired or was declined; the new invitation replaces it,
whoever sent the old one. Turning the setting off takes the right back at once,
including over invitations a member sent while it was on; the invitations
themselves stay valid until an admin withdraws them. The setting is off by
default and seeded by `license` migration `0025`, so an upgrade narrows what
members could do before. It is set in God Mode under **Workspaces → Members can
invite to workspaces**, and reported to signed-in users as `members_can_invite`
on `/api/users/me/instance-config/` and on the invitation `policy/` endpoint, so
the application shows the invite button, the pending-invitation list and the
per-invitation actions only where they would succeed. That is presentation; the
permission class decides.

The public API (`/api/v1/workspaces/<slug>/invitations/`) was already
admin-only (`WorkspaceOwnerPermission`) and is not widened by the setting.
`test_workspace_invite_access_app.py` pins the matrix above.

### Claiming an invitation

An invitation is claimed by its invitee, and the claim needs proof of the invited
address: a verified email on the account, or the token from the invitation email.

| Path                                                                              | Proof required                                                   |
| --------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| `/api/workspaces/<slug>/invitations/<id>/join/` (the emailed link)                | the invitation token; the account email must match               |
| `/api/users/me/workspaces/invitations/` list and bulk accept                      | a verified email; otherwise an empty list and `403`              |
| `/api/workspaces/<slug>/projects/<project_id>/join/<id>/` (the emailed link)      | the invitation token; the account email must match               |
| `/api/users/me/workspaces/<slug>/projects/invitations/` list                      | refused (`405`); the self-service list never returns invitations |
| accepted invitations applied at sign-in (`process_workspace_project_invitations`) | a verified email                                                 |

The self-service list never returns the token or the invite link. Accepting with
the token does not verify the account: it proves one invitation, not the email.

`is_email_verified` is set where control of the mailbox is shown: an account
created by a magic code or a provider, a magic-code or GitHub, GitLab or Gitea
sign-in of an existing account, a Google, OIDC or SAML sign-in whose asserted
(and required verified) email equals the account email, a completed password
reset, and a confirmed email change. A password sign-in or sign-up never sets it.
Identity providers are trusted for the address because every provider here only
hands over an address it reports as verified; SAML assertions are trusted as the
operator configured the identity provider. For GitLab and Gitea, "verified" relies
on the operator's instance requiring email confirmation. Auto-join (`SSO_AUTO_JOIN_WORKSPACES`)
does not use invitations and needs no email proof: it requires a domain pinned to
the provider that signed the user in.

The first proof of the mailbox (`is_email_verified` going from false to true)
ends the access that came before it, because a password sign-up may have been
made by someone who does not own the address (`plane/authentication/utils/account_claim.py`).
A magic-code, GitHub, GitLab, Gitea or federated proof replaces the password with
an unusable random one (the owner chooses a new one through set-password); a
reset keeps the password just chosen. Either way every session of the account
ends and its API tokens are deactivated (they are listed as inactive). All of
this and the verified mark are one transaction holding the account's row, so a
cleanup that fails leaves the account unverified and runs again on the next
proof; a profile update writes only the fields it changes, so a request that
read the account before the proof cannot write the old password back. The
proving sign-in's own session is created afterwards and stays. Instance
administrators are exempt: the administrator created at setup signs in with the
password chosen there. For that reason an account is promoted to instance
administrator only once its address is verified: `POST /api/instances/admins/`
answers 400 otherwise, and the `create_instance_admin` management command refuses
unless the operator passes `--allow-unverified-email` (it then warns). Creating an
API token takes the same row lock as the proof; a token request authenticated
before a proof that committed meanwhile is refused with 401, so no active token
outlives the proof (instance administrators, exempt from the cleanup, are not refused). A confirmed email change ends
every session of the account, in the same transaction as the new address.

Every comparison of a presented secret with a stored one (invitation tokens, OAuth
state, the SAML correlation cookie) goes through `plane.utils.constant_time.secret_equals`,
which compares UTF-8 bytes, so a value that is not ASCII is refused rather than
raising. An empty value never matches.

With `ENABLE_SIGNUP=0`, only an invitee signs up. A magic-code or provider sign-up
needs an active invitation for the address. A password sign-up must also carry
that invitation's token in `next_path`, which the invite link brings to the form. Either sign-up stamps the invitation's `signup_authorized_at`, so one invitation authorizes one sign-up, as on the federated path.
The web application keeps the invite link (query string included) through the
sign-in redirect, the sign-in and sign-up screens and the provider start URLs, and
`get_safe_redirect_url` encodes `next_path` so the link returns as one value.
`validate_next_path` also requires the fully percent-decoded form of `next_path`
to pass the same checks unchanged (at most three rounds of decoding).
A project invitation is applied only by the join endpoint, for the signed-in
invitee presenting its token; sign-in applies accepted workspace invitations
only. Creating an invitation takes `emails` as a list of `{"email", "role"}`
objects with a workspace role (5, 15 or 20); any other shape answers 400.
`test_invitation_email_proof_app.py` pins these rules.

### Project invitations

A project admin invites to a project through
`/api/workspaces/<slug>/projects/<project_id>/invitations/`. The **Add members**
dialog of a project does not use it: it adds workspace members directly.

Accepting a project invitation also adds somebody new to the workspace. So:

- **Creating.** A project admin may invite an address that belongs to an active
  member of the workspace. Any other address (no account, no membership, or a
  deactivated membership) also takes the right to invite to the workspace: a
  workspace admin, or a member where `ALLOW_MEMBERS_TO_INVITE` is on. The rule is
  `can_invite_to_workspace` in `plane/app/permissions/workspace_invite.py`, which
  the workspace invitation endpoints use too. One address that may not be invited
  refuses the whole list with `403`, before anything is stored or sent. The answer
  is the same for all three cases and names no address. A project admin learns
  nothing new from it: the workspace member list already shows members and admins
  every member's address and whether the membership is active.
- **Members of the project.** An address of an active project member, the sender's
  own included, refuses the whole list with `400`; their role is changed on the
  member list. A project admin can already read these addresses in the project's
  member details and the workspace member list. The same address twice in one list
  is refused too.
- **Accepting.** The sender is held to the same rules at that moment: they must
  still be allowed to manage the project's invitations and, where accepting would
  add a workspace membership, to invite to the workspace. If the sender has lost the
  right, or is not recorded, the answer is `403` with the code
  `sender_cannot_invite`. The invitation is not withdrawn. A former member needs an
  invitation to the workspace first (`403`, `workspace_invitation_required`).
  Neither refusal spends the invitation: the link works once the reason is gone.
- **The role.** What counts is the day of accepting, not of inviting. A workspace
  guest or admin gets their workspace role ([below](#workspace-guests-and-admins-in-projects)),
  a workspace member the role in the invitation. Somebody who is already an active
  member of the project keeps the role they have: the answer is recorded and
  nothing else changes.
- **Removal.** Ending a project membership withdraws the person's unanswered
  invitations to that project, so an earlier link does not bring them back. This
  covers removal by an admin (in the app or through the public API), leaving, and
  removal from the workspace, leaving it or deactivating the account, which withdraw
  the invitations to every project concerned. Changing the address of an account
  withdraws the invitations to the old one, which a later removal would not find.
  Each of these calls `withdraw_project_invitations`; a new way to end a membership
  or to change an address has to call it too.
  Adding somebody directly leaves their invitation alone: while they are a member it
  changes nothing, and it goes when the membership ends.
- **At the same time.** Accepting, changing a workspace role and removing somebody
  lock the rows they use in one order: invitation, workspace membership, project
  membership. A demotion or removal that overlaps with accepting is never lost.
- **Projects that are gone.** The link answers `404` when the project or the
  workspace is deleted, and while the project is archived. Restoring an archived
  project makes the link work again until it expires.
- **Expiry.** An invitation can be answered for seven days from its creation. This
  is computed from `created_at`, so it also covers invitations stored earlier.
  There is no resend: to renew an invitation, withdraw it and invite the address
  again.
- **The link.** Only the email carries the token, in a link to
  `/project-invitations/`. API responses contain neither the token nor the text of
  the email. The read endpoint of the link needs no session and returns the project
  and workspace names, the role, the state and the expiry, but not the invited
  address. To somebody signed in it also says whether the invitation is for their
  account (`is_invitee`).

Links sent before this carry no token and cannot be accepted; invite those
addresses again. A project invitation does not authorize a sign-up: with
`ENABLE_SIGNUP=0`, invite a person without an account to the workspace first.
`test_project_invitation_link_app.py` pins these rules.

### Workspace guests and admins in projects

Workspace guests and admins hold the same role in every project. Only a workspace
member can have a project role that differs from their workspace role.

- **Guests** are held to it in the app and the public API: adding a member, changing a
  role, the public API, the lead of a new project, copying a project, joining through
  the identity provider and accepting an invitation. Making somebody a workspace
  guest lowers all their project roles.
- **Admins** cannot be added or invited to a project with a lower role, and get the
  admin role when they join by themselves or accept an invitation. A lower role can
  still be stored: from before a promotion, or by a role change, the public API
  or an identity provider rule. It does not limit them where
  `allow_permission` decides: it gives a workspace admin who is an active member of
  the project the rights of a project admin, whatever the stored role.

## What the instance tells a visitor without a session

`/api/instances/` is `AllowAny` because every sign-in page reads it before anyone
has a session. Without a verified console session it answers only what those
pages and the failure pages render: the sign-in methods and whether sign-up is
open, whether email can be sent, the branding, the licence offer
(`product`, without the running version) and the console's setup state
(`is_setup_done`, `workspaces_exist`). The allowlists are
`ANONYMOUS_CONFIG_KEYS`, `ANONYMOUS_PRODUCT_KEYS` and `ANONYMOUS_INSTANCE_KEYS`
in `plane/license/api/views/instance.py`.

Everything else — the instance's name, id, domain and version, the default
workspace, integration identifiers, limits and internal URLs — goes to a
signed-in user through `/api/users/me/instance-config/`, which the web app loads
after it has the current user. That route sits outside `/api/instances/`
because the session middleware reads the console cookie on any path containing
`instances`, so the application session never authenticates there. Both routes
read one cached payload, stored under the `/api/instances/` key that
configuration writes invalidate.

A console session that has passed the password but not the second factor is
authenticated yet gets the public answer: the full payload follows
`InstanceAdminPermission`, not `is_authenticated`.

Forgot-password answers the same way, and does the same work in the request,
whether or not an account exists: the account is looked up in a background
task (see [Sign-in rate limits](sign-in-rate-limits.md#forgotten-password-requests)). The
email check on the sign-in form still says whether an address has an account,
because the form chooses the next step from that answer; it is rate-limited by
`AuthenticationThrottle`.

## Assets served without a session

`StaticFileAssetEndpoint` is deliberately `AllowAny`, but not uniformly:

| Entity type                 | Who may read it                                               |
| --------------------------- | ------------------------------------------------------------- |
| `USER_AVATAR`, `USER_COVER` | anyone — rendered on sign-in screens and public boards        |
| `WORKSPACE_LOGO`            | workspace members                                             |
| `PROJECT_COVER`             | project members, **or** anyone while the project is published |

A project cover follows publication rather than membership because the public
board lists it. Gating covers on membership alone would break published boards —
worth re-checking before changing this table.

## The instance-admin console

The console is a separate authentication world: its own session cookie (selected
by the substring `instances` in the request path), its own permission class, and
no relation to workspace membership. It is **not** covered by the domain policy —
it checks the password directly rather than going through the provider adapters —
so it carries its own second factor instead. See
[second factor for the God Mode console](god-mode-second-factor.md).

Two consequences for anyone adding an endpoint there:

- It **must** be mounted under a path containing `instances`, or the session
  middleware will read and write the application session instead.
- `InstanceAdminPermission` requires a second-factor marker in the session, so
  `force_authenticate` is not enough in tests. Use
  `plane/tests/support/admin_session.py`.

## Configuration that participates in authorization

| Setting                        | Effect                                                |
| ------------------------------ | ----------------------------------------------------- |
| `ENABLE_SIGNUP=0`              | account creation requires an invitation               |
| `DISABLE_WORKSPACE_CREATION=1` | only instance administrators create workspaces        |
| `SSO_ENFORCED_DOMAINS`         | pins an email domain to designated identity providers |
| `SSO_AUTO_JOIN_WORKSPACES`     | places federated users into a workspace on sign-in    |
| `ALLOW_MEMBERS_TO_INVITE=1`    | members, not only admins, send workspace invitations  |

An account with no membership sees no content, so those two flags are what make
"anyone can sign in" safe. See [federated SSO security](federated-sso-security.md).
