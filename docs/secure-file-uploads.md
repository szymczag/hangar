# Secure file uploads

Hangar uploads browser-selected files directly to the configured S3-compatible
object store. Browser-provided filenames, MIME types, sizes, and completion
requests are untrusted hints; they do not publish an object.

## Validation flow

1. The API sanitizes the filename, enforces `FILE_SIZE_LIMIT`, and derives a
   canonical MIME type from an explicit, case-insensitive extension allowlist.
2. The browser receives a presigned POST for a server-generated `pending` key.
   The policy fixes the key and Content-Type, limits the object to the declared
   size, and expires after ten minutes.
3. Completion performs an object HEAD, requires the exact declared size and
   Content-Type, and reads no more than 64 KiB under an ETag precondition.
4. `libmagic` identifies binary formats. Signatureless text formats require a
   textual UTF-8 prefix without NUL or excessive control characters.
5. The API conditionally copies the validated ETag to a new final key. Only
   that key is marked uploaded and attached to the application entity.

Steps 3 to 5 wait up to 5 seconds for a connection to the storage and 30 seconds
for each answer, and try twice. The storage has to finish the copy of the largest
file you allow (`FILE_SIZE_LIMIT`) within those 30 seconds. Other storage calls
during a request have the same limits. Background tasks, such as copying the
images of a duplicated page, wait up to 60 seconds and try up to five times.

The staging key is deleted after its presigned credentials expire. A recurring
task removes abandoned pending assets and their objects after one hour.
Server-side HEAD, GET, COPY, upload, and delete operations always use the
configured internal object-storage endpoint. Presigned browser URLs use a
separate configured public endpoint, or the trusted `WEB_URL` compatibility
fallback for the bundled object storage (`USE_MINIO=1`). Request `Host` headers never select an outbound storage
destination.

On that `WEB_URL` fallback, `MINIO_ENDPOINT_SSL=1` makes presigned URLs use
https even when `WEB_URL` is http, for an install whose TLS ends at a proxy in
front of it. Asset URLs and work item export download links follow the same
rule. With `MINIO_ENDPOINT_SSL` unset or `0`, they use the scheme of `WEB_URL`.
An explicit public endpoint (`AWS_S3_PUBLIC_ENDPOINT_URL`) is used as written.

Without the bundled object storage (`USE_MINIO=0`), export download links are
signed for `AWS_REGION`, also when `AWS_S3_ENDPOINT_URL` points at a regional S3
endpoint. With `AWS_REGION` empty, boto3 picks its default region.

## Upload rate limit

Every request that creates a file asset spends one per-user budget: the
`asset_upload` rate, read from `ASSET_UPLOAD_RATE_LIMIT` (DRF format
`<count>/<period>`, a count from 1 to 999999 and a period DRF reads by its first
letter, `s`, `m`, `h` or `d`, so `60/m`, `60/min` and `60/minute` are the same;
default `60/minute`; anything else stops the API at startup). The request over
the budget gets 429 with a `Retry-After` header. The budget is shared, so moving to
another upload endpoint does not reset it, and a session and an API key of the
same user spend the same budget. It covers the create (POST) method of:

- the v2 user, workspace and project asset uploads and work item and epic
  attachments (`/api/assets/v2/...`);
- asset duplication (`/api/assets/v2/workspaces/<slug>/duplicate-assets/<id>/`),
  which also keeps its limit of five copies a minute per source asset;
- the legacy multipart workspace, user and work item attachment uploads;
- the public API user, server user and generic asset uploads and work item
  attachments (`/api/v1/...`), on top of `API_KEY_RATE_LIMIT`;
- the public board's comment image upload (`/api/public/assets/v2/anchor/...`);
- the instance administrator's branding images;
- the work item export (`/api/workspaces/<slug>/export-issues/`), one unit per
  export, since its background job stores the export file. Exports are also
  limited per user to `ISSUE_EXPORT_RATE_LIMIT` requests (default `10/hour`); a
  request that limit refuses spends no upload budget. The export file is
  private: it is read only through the presigned URL the export records.
  Export files written with the bundled object storage before 0.9.3 were
  public-read and stay so until `delete_old_s3_link` deletes them, at its first
  daily run after they are 8 days old. No stored object is written with an ACL:
  `AWS_DEFAULT_ACL` is unset;
- page duplication
  (`/api/workspaces/<slug>/projects/<id>/pages/<id>/duplicate/`), which copies
  the page's images in the background and therefore spends one unit per
  distinct uploaded image the source page embeds, all at once when the request
  is made. An image id spelled in upper case or without dashes is the same
  image: it is counted, copied and re-pointed once. A page without images
  spends nothing. A page embedding more images than the whole budget could
  never be paid for and is refused with 429, no `Retry-After` and the error
  code `UPLOAD_EXCEEDS_BUDGET` (5901; every other 429 carries
  `RATE_LIMIT_EXCEEDED`, 5900), without spending anything; raise `ASSET_UPLOAD_RATE_LIMIT` to duplicate it. Images
  the caller cannot read are counted but not copied. The background copy
  stores at most the number of files the request was charged for; see below
  for what happens to each image. Page duplication is also limited per user to
  `PAGE_DUPLICATE_RATE_LIMIT` requests (default `30/minute`), which bounds
  pages without images too. A request that limit, or any other throttle of the
  route, refuses spends no upload budget.

Copying a work item together with its sub-work items stores files without
spending the budget: at most 50 of their images, copied in the background. Such
requests are limited per user to `ISSUE_COPY_RATE_LIMIT` (default `30/hour`)
instead, and one over that limit gets 429 before anything is created. Creating a
work item without copying sub-work items is not counted.

### What a page duplicate does with each image

The background copy re-reads the new page and sorts each embedded image:

- **Copied:** an uploaded, validated image of the page's own project that the
  caller may read, within the charged count. The copy gets its own file and
  the image is re-pointed at it.
- **Removed:** an image the caller may not read, one whose metadata or stored
  copy does not validate, and one over the charged count (images added after
  the request). A copy must not show what its creator could not read, and must
  not store more than was paid for.
- **Kept pointing at the source:** an image the copy does not take on: one
  uploaded for another kind of record (pasted from a work item, for example),
  a legacy upload from before validation, an image of another project, or an
  id with no asset. It renders exactly as in the source, because every image
  read is authorised against that asset (its project membership included), not
  against the page that shows it. This is how page duplication behaved before
  the copy was bounded.
- **Storage errors** (no ETag on the source, a copy that fails or cannot be
  read back) are retried three times, after 10, 20 and 40 seconds. A retry
  reuses the copies already made, so no image is copied twice, and every copy
  any attempt stored counts toward the charged count, so it is never exceeded,
  even when the page changes between attempts. Copies deleted by the user in
  the meantime still count. A copy made for an image the page no longer embeds
  is retired by the last attempt: its record is deleted and marked so it
  cannot be restored, and its stored file removed. A copy the page embeds
  itself is never retired, and each copy carries the id of the task that made
  it, so a repeated or forged task message cannot retire another run's copies.
  An image that still fails is kept pointing at the source.
- **Edits while the copy runs:** the result is written in one transaction
  that locks the page row and reads its description again. A copy whose
  source the description now embeds replaces it; a copy the description
  embeds itself stays; any other copy the task made or reused is retired.
  Images added in the meantime keep their source. Stored files of retired
  copies are deleted only after that transaction commits, and a file that any
  other record names, deleted or not, stays. The live server's conversion of
  the new description is saved under the row lock again, and only while the
  description is still the one converted and no save has happened since the
  rewrite (`updated_at` unchanged); an edit made meanwhile, even one reverted
  to the same HTML, keeps its own collaborative state. The worker's saves
  keep the page's `created_by` and `updated_by` from the duplicate request.
- **Bookkeeping stays on the server:** `storage_metadata` in API responses
  never carries `CopyTaskId`, `ValidationSource` or `RetiredBy`.

The page duplicate has no notice back to the user. The worker returns the
counts (`copied`, `dropped`, `truncated`, `kept`, `failed`, `retired`) as the
task result and logs them as `page:assets-copied`; it also logs
`page:assets-truncated` for images over the count and `page:assets-dropped`
when any were removed or kept after storage errors.

The API exposes `Retry-After` to cross-origin clients (`CORS_EXPOSE_HEADERS`),
and the web app reads it on a 429. Page duplication refused with
`UPLOAD_EXCEEDS_BUDGET` says the page has more images than can be copied at once
and that an administrator can raise the upload limit; a missing `Retry-After`
alone is not taken to mean this. On any other 429, page duplication and work
item and epic attachment uploads say to try again in that many seconds, rounded
up, in whole hours (rounded up) when the wait is over an hour, or "shortly" when
the response has no readable `Retry-After`. An attachment failure shows one
toast. The editor does not report a refused image upload: an
image pasted, dropped or picked into it keeps its local preview, though it was
not stored, and the error goes only to the browser console. A refused copy of an
existing image (pasting an image from another page) shows "Error loading image".

Completing an upload (PATCH), reading, downloading, restoring, binding and
deleting are not counted and never refused by this limit.

The budget is keyed on the signed-in user only. An unauthenticated request to
any of these routes is refused (401 or 403) and never keyed on its address. DRF
takes the client address from `X-Forwarded-For`, which a client can write:
the whole header when `NUM_PROXIES` is unset, an entry counted from its end
when it is set (trustworthy only when exactly that many proxies rewrite the
header). No upload route accepts an anonymous caller.

The limit is checked after authentication and the view's permission classes
(such as workspace or project membership on the public API and the public
board), but before checks made inside the handler, including the role check of
the `@allow_permission` decorator most app routes use. A request that the role
check, the payload validation or a missing entity later refuses has still
spent its unit. The upload budget is checked after the route's other
throttles and only when they all allowed the request.

The Todoist import does not spend this budget. Its Execute step (not Preview,
which stores nothing) stores the CSV source, at most 5 MiB, in the private
imports bucket; only a workspace administrator can start one, it is limited per
user and per workspace (`TODOIST_IMPORT_EXECUTE_USER_RATE` and
`TODOIST_IMPORT_EXECUTE_WORKSPACE_RATE`, by default three and ten an hour), and
`TODOIST_IMPORT_MAX_ACTIVE_SOURCE_BYTES_PER_WORKSPACE` bounds the total size of
the sources of a workspace's active imports only.

Project duplication, which copies the project's cover and its work items'
description images, does not spend this budget. It has its own per-user
(`PROJECT_DUPLICATE_USER_RATE`, default ten an hour) and per-workspace limits,
and only a project administrator can start or retry one; a retry resumes the
same job and copies nothing it already copied. No other route copies a work
item's images on the server. Sign-in and sign-up do not spend it either: the
authentication flow mirrors the identity provider's avatar, from a URL the
provider supplies, for an account that has no session yet, and is limited per
client by `AUTHENTICATION_RATE_LIMIT`.

The default leaves room for ordinary use: each pasted or dropped image or
attachment is one request, and moving a create dialog to another project copies
each of its pending images once, so the dialog's images count twice. Lower it to
tighten abuse protection, or raise it for an integration that uploads in bulk
through the public API.

### Upgrade order for the page copy bound

The web pod passes the charged count to the background copy as the keyword
`max_copies`. A worker from hangar-v0.8.0 or earlier (any release before the
one that ships this change) does not know that keyword and fails the task, so
the duplicated page keeps pointing at the source page's images. When upgrading,
**roll the Celery workers before the API pods**: a new worker still runs a task
queued by an old API pod without `max_copies`, copying every image as before
and logging `page:copy-unbounded-deprecated`. That compatibility path is
removed in the next release, so drain the queue of tasks from the previous
release before upgrading past this one. A `max_copies` that is not a
non-negative integer copies nothing and logs `page:copy-bound-invalid`.

The task does not accept unknown keywords instead: an older worker that
silently ignored a bound it did not understand would copy without one, which
is the failure this bound exists to prevent. Refusing the task fails closed.

## Rendering policy

Only validated JPEG, PNG, GIF, and WebP assets used as avatars, logos, or covers
are rendered inline. Attachments and all other formats are returned with
`Content-Disposition: attachment` and an `application/octet-stream` response
type. SVG, XML, JavaScript, and similar active formats therefore cannot execute
in Hangar's origin.

Public inline assets must carry the current server-generated validation-version
marker. Assets uploaded before this validation boundary was introduced are not
implicitly trusted from their old filename or client-supplied MIME metadata.
On first access, eligible legacy avatars, covers, logos, and project covers are
checked against their current object size, immutable ETag, filename policy, and
actual bounded content signature. A valid raster is copied conditionally to a
new immutable key with canonical metadata and marked with the current validation
version. Invalid, missing, active-content, or changed objects remain quarantined
and return `404`; their old object is never made public by the migration. When
no other database row references the old key, it is deleted after the maximum
signed-URL lifetime.
First access queues a deduplicated background revalidation and returns `404`
until that job succeeds, so anonymous requests never perform storage reads,
content inspection, or object copies synchronously. Operators can proactively
process the backlog with the management command before switching traffic.
The trusted validation state lives in a dedicated server-owned database column,
not in the legacy client-writable JSON metadata.
Policy-rejected legacy objects are marked as quarantined so repeated anonymous
requests cannot trigger repeated storage inspection. Transient storage failures
remain retryable.

Operators can pre-validate legacy public assets after deployment instead of
waiting for first access:

```sh
python manage.py revalidate_legacy_static_assets
```

Use `--limit N` to process a bounded batch. The command reports validated,
quarantined, and retryable objects separately and never promotes an object on a
storage or policy failure.

## Legacy multipart compatibility

The legacy workspace, user, and issue-attachment multipart URLs remain
available for older API clients. They now accept only the uploaded `asset` and
the minimum explicit entity context required by that URL. Client-supplied
publication flags, relationships, sizes, MIME attributes, storage metadata,
and object keys are rejected. Django validates the actual multipart filename,
size, canonical type, and bounded content before writing the object once to
the final private storage namespace.

The user legacy route accepts only avatar and cover images. Workspace entity
identifiers are resolved inside the authenticated workspace and, where
applicable, an actively accessible project. The issue legacy route resolves
the issue under the exact URL workspace and project before accepting bytes.
Operators should migrate integrations to the v2 direct-upload flow; the legacy
routes exist only as a constrained compatibility layer.

## Security boundary

This validation protects Hangar from MIME spoofing, active-content rendering,
cross-context publication, and post-validation replacement. It deliberately
does not claim that a downloadable attachment is malware-free. Deployments
that need malware classification must add a separately operated antivirus or
content-disarm pipeline before allowing users to download accepted files.

Completion is idempotent. It is limited to the uploader or an administrator
authorized for the same workspace/project/entity. Validation failures are
logged without filenames or file contents and return stable, non-sensitive
error codes to the client.

Legacy and current mutation routes share the same ownership boundary:
workspace logos require an active workspace administrator, project assets
require their creator or an active project/workspace administrator, and
restoring an asset applies the same checks as deleting it. Bulk association
fails closed unless every uploaded asset belongs to the caller, has one common
entity type, and the target entity has an active link to the URL project.
Private reads and downloads apply the corresponding active workspace/project
membership, page visibility, draft ownership, and user-profile ownership
checks. Server-side duplication accepts only a readable source carrying the
current trusted validation marker, copies it conditionally against its ETag,
and verifies the resulting size and canonical MIME type before creating the
new database row.
An upload must name an existing record: an empty or malformed
`entity_identifier` is refused with 400 for every entity type. A comment that is
still being written has no id, so an image pasted into it names the work item
instead and is held as a pending comment image of that work item. That is
accepted only for a work item of the URL workspace and project the caller may
comment on (a restricted guest only on a work item they created), and the image
is read under the work item's visibility from the start. Once the comment is
saved, the bulk association binds the image to it, and only when the caller
uploaded every image, may edit the comment (its creator, a project
administrator, or a workspace administrator who is a member of the project),
and each image is pending on that comment's own work item or already belongs to
it. An upload or duplication that names a saved comment directly, as the edit
form does, follows the same rule: the caller may edit the comment and can see
its work item. The public board binds images only to the caller's own board
comment, and only images that are unbound, pending on that comment's work item,
or already that comment's; it anchors them to the comment's work item. A
pending image is never moved to another work item, project or comment.
An image whose comment is never saved stays a pending image
of its work item and goes with it; the pending-object sweep below covers only
uploads that were never completed, and the unbound-image sweep only images
bound to no work item at all.
The create work item and create intake item dialogs have no record at all while
they are open, so a description image pasted or dropped there
(`ISSUE_DESCRIPTION`, or `DRAFT_ISSUE_DESCRIPTION` for a new draft) is uploaded
with no `entity_identifier` (the field is left out; empty is still a 400) and,
after the project-member check every project upload has, held as its uploader's
pending image of the URL project. No other entity type accepts a missing
identifier. Creating an upload spends the per-user upload budget described
under [Upload rate limit](#upload-rate-limit). Only the uploader may delete,
restore or complete a pending image; administrators get the 404 a missing one
gets. Every path that saves a record from the dialog (create, create more, save
as draft) binds the dialog's images through the bulk association, retried once;
a binding that still fails leaves the record saved and shows a warning. The
bulk association binds them only when the caller uploaded every image, the
target belongs to the URL workspace and project and is not hidden from the
caller, the caller may edit it (a work item: a project administrator or member,
its creator, or a workspace administrator who is a member of the project; a
draft: its creator), and each image is held in that project and is either bound
to no record yet or already the target's. The bulk association never moves an
image off another work item, draft, comment or page. The write itself restates
these rules (the caller's rows, in the workspace and project, unbound or already
the target's), and a write that changes fewer rows than were checked is rolled
back with a 409. When the record is of the
other kind (a draft saved from work item images, or the reverse), images that
are all still pending are bound and re-typed under the same rules.
Saving a draft from the dialog waits while an image is still uploading or
being copied into a newly chosen project. A pending image binds only in its own
project: when the dialog's project is changed, the client duplicates each image the description shows into the new
project and re-points it, or drops it from the description if the copy fails.
Duplicating an image into one of these dialogs leaves the copy pending in the
same way. Converting a draft into a work item also binds the pending images its
description embeds that the draft's creator uploaded in the draft's project.
A pending image is read by its uploader, and by anyone else only where its
uploader showed it, following the public board's rule (row 206): a work item of
the asset's own workspace and project, not deleted, created by the image's
uploader, last updated at or after the image was created, embedding the asset id
in its description, and not hidden from the reader (a restricted guest only sees
work items they created). An embed placed in anyone else's record, or a record
older than the image, never counts, and drafts never count. The lookup filters
on workspace, project, creator and deletion before the substring scan, and the
decision is cached per image and reader for 60 seconds. This covers rows
upstream's create dialogs left unbound when their bind failed; it is not a
data migration. Work item copy and duplication resolve their sources through
the same read check, so they copy such an image exactly when it is readable. A
pending image nothing embeds stays its uploader's until the unbound-image sweep
below removes it.
Entity association treats UUIDs as untrusted references: private drafts require
their creator, and public pages still require an active project link and
membership in that linked project. Reading an image of a public page follows
the page rule as well: a restricted guest reads only the images of pages they
own, and an image stored without a project counts only through a linked project
where the reader is not a restricted guest. A work item attachment or description image
is anchored only to a work item the caller can see, the rule the dedicated
attachment endpoint applies: a restricted guest only to a work item they
created. The v2 upload, duplication and bulk association and the legacy
multipart upload all apply it, and a hidden work item gets the same 404 as a
missing one. The legacy multipart upload binds a comment image only to a saved
comment the caller may edit, on a work item they can see, the same rule as the
v2 upload. This applies consistently to current,
legacy multipart, bulk, duplicate, and draft-conversion paths.
Project-cover creation, duplication, association, completion, deletion, and
restoration require a project administrator or a workspace administrator, the
same rule as the project settings the cover belongs to; project members and
guests cannot change the project cover through an asset side channel.
Changing any other asset bound to a project (an attachment, a description
image) requires active membership of that project, for a workspace administrator
as well; within it, the uploader, a project administrator or a workspace
administrator may delete, restore, complete or rebind it. An asset of a work item
(an attachment, a description image, a comment image) also requires that the
work item is not hidden from the caller, so a restricted guest changes no asset
of a work item they did not create, their own earlier uploads included.
A project's `cover_image_asset` and a workspace's `logo_asset` accept only that
entity's own cover or logo, or `null`, and refuse any value on create, through
the workspace screens and the instance-admin console alike: the next upload of
that kind deletes whatever the field names as the previous one.
A published board serves, without a session, only the images it shows: a
description image of a work item on the board (not a draft, archived or triage
item), and a comment image bound to a comment on the board (EXTERNAL, on a work
item on the board, with comments enabled). A comment image written on the board
is unbound until its comment is saved, and until then is served only to its
uploader while they are an active member of the project. An older comment image
that was never bound (upstream never bound images pasted into a new comment in
the app) is served when a comment on the board by its uploader embeds it, on its
own work item if it has one. An image pending in the app, an image of an
INTERNAL comment and an image of a work item off the board get the same 404 as
a missing id.
Public Spaces and API downloads render raster content inline only when the
trusted database validation marker is current; historical unvalidated assets
remain available only as forced `application/octet-stream` attachments.

The pending-object sweep includes soft-deleted database rows, retains references
when object-storage deletion is partial or fails, and hard-deletes rows only
after storage confirms the full batch. OAuth avatar mirroring runs outside the
authentication request in a Celery task with soft and hard time limits; URL and
content validation remain unchanged, and the worker publishes the result only
if the user's remote avatar URL is still current.

The unbound-image sweep runs daily at 04:30 UTC. It looks at description
images that were never bound to a record: a create dialog's work item, intake
or draft image (`ISSUE_DESCRIPTION`, `DRAFT_ISSUE_DESCRIPTION`) and a board
comment image (`COMMENT_DESCRIPTION`) bound to no work item, draft, comment or
page, uploaded more than 30 days ago. `UNBOUND_IMAGE_SWEEP` chooses what it
does with those that nothing embeds:

| Value               | Behaviour                                                                                                                    |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `off`               | The task does nothing.                                                                                                       |
| `dry-run` (default) | Deletes nothing; logs each image it would delete (`assets:unbound-sweep-candidate`: id, object key, workspace, age in days). |
| `on`                | Deletes the row and the stored object, and logs each (`assets:unbound-swept`: id and object key).                            |

Any other value stops startup. Compose and Swarm read it from `variables.env`,
the all-in-one image from `plane.env`, and the Helm chart from
`application.unboundImageSweep` (chart `0.9.3` and earlier do not expose it and
run the default, `dry-run`). Every run also logs a summary
(`assets:unbound-sweep`). Review the dry-run lines before switching to `on`.

An image is kept while any stored text of its workspace embeds its id. Every
place a description can be restored from counts:

- every column named `description_html`, `description_json`,
  `description_binary`, `comment_html` or `comment_json`, found from the model
  registry: work items (archived ones included), drafts, comments and their
  descriptions, pages, stickies, and any model added later; and the columns
  copied into a description: a Workshop checklist item's description, which
  becomes a work item's when the template is applied;
- description history: page versions, work item description versions and
  description versions, which the editor restores from;
- soft-deleted rows of all of these. Nothing in the product restores a deleted
  work item or page, but the row is kept for `HARD_DELETE_AFTER_DAYS` (60 by
  default) so that it can be recovered, and the images it embeds stay with it.
  Once `hard_delete` removes the row, its unbound images go on the next run;
- collaborative documents. The live server stores the Yjs state
  (`description_binary`) together with its HTML, and the binary is searched
  too. State the live server has not stored yet exists only for its store
  debounce (ten seconds), far inside the 30 days.

The id is matched in any letter case, in an `image-component` source or a URL
alike. An embed in another workspace does not count: an image is read only in
its own workspace. A table without a `workspace` column (the checklist items)
is scoped through its parent.

A run is bounded: one run at a time (a cache lock), at most 2,000 images per
run (the next run continues after the last one, and wraps around), batches of
200 in which each column is scanned once for the ids it contains, a
statement timeout of 120 seconds and a lock timeout of 5 seconds, and a Celery
time limit of 30 minutes. When a batch reaches either timeout, its rows are
rolled back, its image ids are logged at ERROR
(`assets:unbound-sweep-batch-failed`), and it is passed over; the run and the
next run go on after it, and the batch comes round again when the sweep wraps
around. A timeout after the storage delete leaves rows whose stored objects
are already gone; they are still unbound and are removed on a later pass.

A delete is safe against concurrent saves. The search takes no locks. The
images it leaves are then locked `FOR UPDATE SKIP LOCKED` and must still be
unbound, their references are searched again under that lock, and only then
are they deleted. Every save of a work item, draft, comment, comment
description, page, sticky, project, module or checklist item locks the unbound
images it embeds `FOR KEY SHARE` in the transaction of the save (the live
server's store goes through the same save), so the sweep passes over an image
being saved, and a save that starts while the sweep holds the image waits for
it. A save reads only the searched fields it changes, and at most the first
MiB of each; an id past that is protected by the search alone.

Any writer that bypasses `save` (`bulk_create`, `QuerySet.update`) and writes a
searched column must hold the same way, in the transaction of the write:
`hold_embedded_unbound_images` per row, or `hold_embedded_values` for a
queryset update (`plane.db.embedded_images`). The work item, description,
module and checklist copies do, the copies with one query per batch
(`hold_embedded_rows`). A save holds what differs from the value last loaded
or saved. The history tables (page, work item
description and description versions) are written only from their record's
saved description and add no id of their own.

The one case left is a save that starts after the sweep has locked an image
and before it commits: it waits, then embeds an image that is gone. That
window lasts as long as the last check, one scan of every searched column, each
bounded by the 120-second statement timeout, plus the storage delete; on a
large instance that is minutes, not seconds. The save must also embed an image
more than 30 days old that nothing else embeds; it then shows a missing image,
as an image deleted by its uploader would. An object another row names,
deleted or not, stays in storage, and when storage does not confirm the
deletion the batch is rolled back and retried.
