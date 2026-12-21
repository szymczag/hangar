# Rich-text sanitization

Descriptions, comments, pages and stickies are stored as HTML written by the
editor, but the API accepts that HTML from any client. Everything that stores it
runs it through one allowlist, `validate_html_content` in
`apps/api/plane/utils/content_validator.py`, built on
[nh3](https://github.com/messense/nh3) (Python bindings to the Rust `ammonia`
sanitizer, the server-side counterpart of DOMPurify).

## What the allowlist decides

- **Tags and attribute names.** Script, style, iframe, form and every `on*`
  handler are gone. URL attributes accept `http`, `https`, `mailto` and `tel`.
- **Attribute values.** nh3 does not look inside values, and some values are
  turned into styling or request paths by whoever renders the HTML, so
  `attribute_filter` checks them:
  - colour attributes (`data-text-color`, `data-background-color`,
    `data-background`, `background`, `textcolor`) accept palette keys only; the
    legacy form `var(--editor-colors-<key>-…)` is mapped to its key;
  - `data-text-align` accepts `left`, `center`, `right`;
  - `id`, `data-id` and mention identifiers must be UUIDs (other names can
    clobber globals in a page that renders the HTML);
  - `class` keeps editor-owned classes only (`editor-*`, `language-*`);
  - `image-component src` must be an asset id or an http(s) URL;
  - `input` can only be a checkbox; link targets are always `_blank`.
- **No `style` attribute.** The editor renders colour and alignment as data
  attributes styled by its stylesheet, which is also what lets the
  Content-Security-Policy refuse inline style (see
  [content-security-policy.md](content-security-policy.md)).

The editor checks the same values when it renders (`attribute-guards.ts` in
`packages/editor`). That matters for the collaborative page editor: its updates
travel between browsers through the live server and never pass the API, so the
editor is the one place every path goes through. A test keeps the palette keys
in `content_validator.py` equal to the editor's `COLORS_LIST`.

## Where it is applied

Audited on every model field that stores rich text and every code path that
writes one.

| Field                                                                         | Written by                                                                                                    | Sanitized                                                                                                                                                           |
| ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Issue.description_html`                                                      | app, API v1, Spaces and epic serializers; intake create (app, API v1, Spaces) and intake edit                 | yes, in each serializer or view                                                                                                                                     |
| `IssueComment.comment_html`                                                   | app and API v1 comment serializers; Spaces comments (through the app serializer, body only); Todoist importer | yes                                                                                                                                                                 |
| `DraftIssue.description_html`                                                 | draft serializer                                                                                              | yes                                                                                                                                                                 |
| `Page.description_html`                                                       | page create, page edit, page description endpoint                                                             | yes                                                                                                                                                                 |
| `Sticky.description_html`                                                     | app and API v1 sticky serializers                                                                             | yes                                                                                                                                                                 |
| `Project.description_html`                                                    | app and API v1 project serializers                                                                            | yes                                                                                                                                                                 |
| `Module.description_html`                                                     | app module serializer (API v1 does not accept it)                                                             | yes                                                                                                                                                                 |
| `Description`, `DescriptionVersion`, `IssueDescriptionVersion`, `PageVersion` | copied from the rows above by tasks and model hooks                                                           | inherits                                                                                                                                                            |
| `IssueActivity.old_value` / `new_value` (comment, description)                | `issue_activity` task, from the request body                                                                  | yes, in the task for every call site                                                                                                                                |
| Webhook `old_value` / `new_value` (comment, description)                      | `model_activity` task: validated data from the comment routes, the request body elsewhere                     | yes, in the task for every call site                                                                                                                                |
| Notification e-mails                                                          | `email_notification_task`                                                                                     | yes, a narrower allowlist without `style`, `class`, `id`, forms or images, before the `\|safe` in the template; the whole message then passes `sanitize_email_html` |
| `Notification.message_html`                                                   | nothing writes it; the only update path accepts `snoozed_till`                                                | n/a                                                                                                                                                                 |
| AI assistant `response_html`                                                  | not stored; returned to the browser                                                                           | model output is escaped, only line breaks become `<br/>`                                                                                                            |
| Work item and project copies, seeds                                           | copy stored rows or bundled data                                                                              | inherits                                                                                                                                                            |

Stored HTML reaches readers through the editor (web and space), through the API
(integrations) and through notification e-mails. The editor would drop most of
what the allowlist removes; the API and e-mails would not, which is why every
write path sanitizes rather than relying on the editor.

## JSON nesting depth

No request body reaches the recursive JSON decoder without a depth check first.
The API's JSON parser (`DepthLimitedJSONParser` in
`apps/api/plane/utils/parsers.py`, the default for every DRF view) answers
**400** to a body nested deeper than **256** levels before decoding it, with
`"error_code": "json_too_deep"` in the response body. The check reads the text
the decoder would read: bytes are decoded once, in the encoding JSON detection
picks, and that same string is checked and parsed.

The same bound applies wherever the API decodes JSON itself:

- a JSON value sent in a form or multipart field. Every serializer JSON field
  is `DepthLimitedJSONField` (`plane.utils.serializer_fields`), including the
  fields `ModelSerializer` generates for a model `JSONField`; a value over the
  limit fails validation with the code `json_too_deep`.
- a filter query parameter, an import configuration, and an identity
  provider's response (`plane.utils.json_depth`).
- an identity provider's ID token. The header and claims allow 32 levels and
  are checked before the token library decodes them.
- a security-key response. The credential and its client data allow 32
  levels, and each response field is capped at 64 KiB, before the WebAuthn
  library reads them.

Rich-text documents are the deepest legitimate payloads: each nested list costs
four levels, so a page with about sixty nested lists inside a table still
saves. When the live server's save is refused with `json_too_deep`, it stops
syncing that page as it does for a page over the size limit: editors see a
banner asking them to reduce the nesting of lists, tables or callouts, and the
connection is closed so the same document is not sent again in a loop.

After the server closes a page this way, the browser keeps the editor's
content but does not send it again on its own: it does not reconnect on focus,
when the tab becomes visible or when the browser comes back online, and the
automatic HTTP fallback save does not run. Coming back online refreshes the
workspace's data behind the open page, which stays as it was: live sync stays
off until the page is reloaded or another page is opened, and the banner stays.
(If that refresh finds that the user was removed from the workspace, the
workspace shows its no-access screen instead.)
Pressing Ctrl+S makes one save attempt, so a page whose content was reduced can
be saved. Once that save succeeds, a notice replaces the limit
banner and says that changes are being saved, and the autosave runs again
every 30 seconds, until the API refuses the page again. The header still says
the connection is lost, as live sync is off; reloading the page resumes live
collaboration. Other forced closes (an
administrator's, a restart) reconnect as before.

The fallback save, used while the live connection is lost, stops its automatic
attempts when the API refuses the document itself (a 4xx such as 400
`json_too_deep`, 413, 401, 403, 404 or 409, which sending it again cannot
change) and says so in a banner: the limit, an ended session, or that changes
are not being saved. The next loss of the connection or Ctrl+S tries again.
Other failures are retried after 2 s, doubling up to 60 s, and keep being
retried at that interval. Failures are counted across losses of the
connection, and from the fifth a banner says that changes are not being saved;
the count and the banner end only when a save succeeds or live sync is back.

When a page is locked or archived while someone is editing it, the API refuses
their next save. Whether the live server or the fallback save sent it, the
page is marked locked or archived, becomes read-only, and a banner says that
changes made after it was locked or archived were not saved. Nothing is sent
again. The banner stays when live sync comes back and ends when the page is
unlocked or restored, or another page is opened. Users who cannot edit the
page do not see it.

The request log stores a body nested deeper than 32 levels as a size marker
only, and the Content-Security-Policy report endpoint refuses such a report,
so nothing from an over-deep body is logged.

`python manage.py resanitize_rich_text` also lists stored JSON values (any
model `JSONField`) nested deeper than 256 levels, by model, field and id. It
only reports them: a client cannot save such a value back unchanged, so an
editor has to reduce its nesting.

## Rows written before the current rules

Rows stored before a rule existed keep what they were stored with. The command
below reports them, and rewrites them when asked:

```bash
python manage.py resanitize_rich_text           # report only; writes nothing
python manage.py resanitize_rich_text --apply   # rewrite the affected rows
```

It scans every field in the table above, including soft-deleted rows. A row is
counted as **affected** when sanitizing removes a tag or attribute or changes an
attribute value; a row whose only difference is serialization is reported but
never rewritten. The report names up to ten affected ids per field, so the
content can be looked at before `--apply`. Rewrites use `bulk_update`, so they
create no activity, version or notification.

Collaborative documents (`description_binary`) are not rewritten: changing a Yjs
document outside its editing session would give it a history the clients do not
share. The editor's render-time checks cover them.

## Object storage served on the application origin

Uploads are private and served through short-lived signed URLs with a forced
download disposition and `application/octet-stream`. The inherited
`manage.py update_bucket` command is the exception: meant for migrating old
public buckets, it sets a public-read policy on the whole bucket while it checks
permissions, then leaves every object that existed at that moment publicly
readable. Nothing in this repository runs it; it only runs by hand.

To check a deployment, read the bucket policy:

```bash
aws s3api get-bucket-policy --bucket <bucket> --endpoint-url <endpoint>   # S3-compatible
mc anonymous get <alias>/<bucket>                                          # MinIO client
```

"No policy" (or `NoSuchBucketPolicy`) is the expected state. A policy granting
`s3:GetObject` to `"Principal": "*"` means the command was run; remove it with
`aws s3api delete-bucket-policy` (or `mc anonymous set none`). Behind Caddy the
bucket route also sends `X-Content-Type-Options: nosniff` and
`Content-Security-Policy: sandbox`, so a public object cannot run as a page on
the application origin even then.
