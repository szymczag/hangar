<!--
Copyright (c) 2026-present Maciej Szymczak and contributors
SPDX-License-Identifier: AGPL-3.0-only
See the LICENSE file for details.
-->

# Duplicating a project

Hangar can copy a project's **configuration** into a new project, so a project
that is set up the way your team works can be used as a template.

This is on for every instance. There is no feature flag and nothing to
configure.

## What a copy contains

| Always copied                                                                                                          | Copied unless you opt out         | Copied only if you opt in                                                            | Never copied                                                             |
| ---------------------------------------------------------------------------------------------------------------------- | --------------------------------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| Project settings, feature toggles (cycles, modules, pages, intake, time tracking, work item types) and the cover image | Labels, including their hierarchy | Members and their roles                                                              | Comments, attachments, activity, work logs and subscribers of work items |
| States, including the triage state                                                                                     | Estimates and their points        | Cycles                                                                               | Pages                                                                    |
| Work item types                                                                                                        | Intake configuration              | Modules, with their links                                                            | Webhooks                                                                 |
|                                                                                                                        |                                   | Views, subject to the privacy rules below                                            | Published boards, favourites, drafts, notifications, import history      |
|                                                                                                                        |                                   | Work items, copied in the background (see [Copying work items](#copying-work-items)) |                                                                          |

The copy always gets a **new name and identifier**, and the person who made it
becomes its project lead and an admin.

### Why some things are not copied

**Work items, by default.** A template is a shape, not a backlog, so work items
are copied only when you ask for them, and then without their comments,
attachments, activity history and work logs.

**Webhooks.** A copied webhook would start posting a new project's events to an
endpoint whose owner never asked for them. Re-attach webhooks deliberately.

**Members, by default.** Copying membership grants people access to something
they have not asked for. Ask for it explicitly when you want it. When you do,
everyone the copy adds is emailed, exactly as if you had added them by hand, and
each person's role is capped to their workspace role — a workspace guest cannot
land in the copy holding a member role even if the source says otherwise. That
adjustment is reported as `members:role-adjusted`, and anyone who has since left
the workspace is skipped as `members:not-in-workspace`.

**Someone else's private views.** A view whose access is private and which you
do not own is skipped. The response reports this as `views:private`.

**A lead or default assignee who is not in the copy.** Rather than leaving a
reference to somebody with no access, these are dropped.

Anything skipped is listed in the response's `copy_summary.skipped`.

### Things that are reset rather than carried over

- `external_source` and `external_id` are cleared everywhere. These identify
  rows that came from an import, and a copy is not the same row — carrying them
  over would make a later Todoist re-import skip work it believes it already
  created.
- Cycle progress snapshots, archive timestamps and lock flags start empty.
- Saved view filters are translated into the copy's own states and labels.
  Anything with no counterpart is dropped, reported as `views:unmapped-filters`.

## Who can do it

Two separate permissions, both required:

1. **On the source project** — an active **Admin**. Workspace admins are not
   exempt: an admin who is not a member of the project cannot copy it. This is
   what stops a project whose visibility is _Secret_ being copied out by someone
   who cannot otherwise open it.
2. **In the workspace** — Admin or Member, the same bar as creating any project.

Members and guests cannot duplicate a project. Admin is required rather than
Member because the copy re-links the source's custom work item types, and a
type's definition can be edited by an admin of _any_ project that links it — so
letting a member duplicate would hand them admin control over definitions shared
with projects they do not administer.

## The API

```
POST /api/workspaces/<slug>/projects/<project_id>/duplicate/
```

Every field is optional.

```jsonc
{
  "name": "Marketing (Copy)", // omitted: derived as "<name> (Copy)", then "(Copy 2)" ...
  "identifier": "MKTG2", // omitted: derived from the source's identifier
  "network": 0, // omitted: inherits the source's visibility
  "include": {
    "labels": true, // default true
    "estimates": true, // default true
    "intake": true, // default true
    "members": false, // default false
    "cycles": false, // default false
    "modules": false, // default false
    "views": false, // default false
    "work_items": false, // default false
  },
}
```

`states` and `work_item_types` are always copied and cannot be switched off — a
project without them cannot hold work. An unrecognised key in `include` is
rejected rather than ignored, so a typo cannot silently do nothing.

On success the response is the created project, in the same shape as project
creation returns, plus:

```jsonc
"copy_summary": {
  "source_project_id": "...",
  "counts": { "states": 6, "labels": 12, "members": 1 },
  "skipped": ["webhooks:not-copied"]
}
```

### Errors

| Status | `error`                                   | Meaning                                                                             |
| ------ | ----------------------------------------- | ----------------------------------------------------------------------------------- |
| 400    | `PROJECT_NAME_ALREADY_EXIST`              | The name you supplied is taken in this workspace                                    |
| 400    | `PROJECT_IDENTIFIER_ALREADY_EXIST`        | The identifier you supplied is taken                                                |
| 400    | `PROJECT_ARCHIVED`                        | The source project is archived; restore it first                                    |
| 400    | `PROJECT_TOO_LARGE_TO_COPY_SYNCHRONOUSLY` | See below                                                                           |
| 400    | `PROJECT_TOO_LARGE_TO_COPY`               | More than 20,000 work items to copy; `detail.limit` is `work_items`                 |
| 409    | `PROJECT_COPY_ALREADY_RUNNING`            | Work items asked for while another work item copy in this workspace is still active |
| 429    | —                                         | Rate limited; see below                                                             |
| 403    | —                                         | You are not a member of the source, or cannot create projects here                  |
| 404    | —                                         | No such project in this workspace                                                   |

## Copying work items

With `"work_items": true` the request copies the configuration as usual and
then queues a background job that copies the work items. The response's
`copy_summary.work_items` holds the job's id, its status (`queued`) and the
number of work items to copy.

- Each copy keeps its source's number. The numbers are reserved before the
  request returns, so a work item someone creates in the copy meanwhile gets the
  next free number.
- Parents, relations between copied work items, labels, assignees who are
  members of the copy, links, custom property values and the description,
  including its images, are copied. Cycle and module membership is copied only
  when cycles or modules are copied too. Anything left out is reported, for
  example `work_items:relations-outside-copy` or
  `work_items:assignees-not-in-copy`.
- Comments, attachments, activity history and work logs are not copied, and the
  job reports each of them as `work_items:<kind>-not-copied`.
- One work item copy runs per workspace at a time, and at most 20,000 work items
  are copied.

Follow the job with:

```
GET /api/workspaces/<slug>/projects/<copy_project_id>/copy-status/
```

which any member of the copy may read. It returns `{"job": null}` for a project
that was not copied with work items, or the job's `status` (`queued`,
`processing`, `completed`, `completed_with_errors`, `failed`, `cancelled`),
`stage`, `total`, `copied`, `counts`, `skipped` and `errors`. A project admin can
resume a failed job with `POST .../copy-status/retry/`; it adds only what is
still missing. A job whose worker stopped is picked up again by a periodic
sweep.

## Size limits

A copy runs in one database transaction inside the request, which keeps it
atomic: either the whole project appears or none of it does. That only holds
while the copy is small. Beyond any of these the request is refused with
`PROJECT_TOO_LARGE_TO_COPY_SYNCHRONOUSLY` and a `detail` object showing the
counts:

- more than 200 members
- more than 500 cycles and modules combined
- more than 5000 rows in total

These are deliberately conservative: past them the transaction holds a lock long
enough to delay other people creating projects in the same workspace. If you are
hitting them, that is the signal to move this work to a background job rather
than to raise the numbers. Work items do not count towards them: they are copied
by the background job, outside that transaction.

## The cover image

The copy gets its own copy of the source's cover, not a reference to it —
`cover_image_asset` is a single foreign key, so sharing the row would make
deleting either project take the other's cover with it.

The file is duplicated after the database transaction commits, because an object
copy in storage cannot be rolled back with it. A cover that cannot be copied is
not worth failing a project over, so the copy is created without one and the
response says `cover_image:failed` (or `cover_image:unreadable` if the source
asset is gone or unreadable).

## Rate limits

The copy holds a lock on the workspace while it runs, so duplication is rate
limited per user and per workspace. Both are configurable:

| Setting                            | Default   |
| ---------------------------------- | --------- |
| `PROJECT_DUPLICATE_USER_RATE`      | `10/hour` |
| `PROJECT_DUPLICATE_WORKSPACE_RATE` | `30/hour` |

The workspace limit is not redundant with the user limit: several people each
staying under their own limit can still stall project creation for everyone else
in the workspace. Exceeding either returns `429`.

## Known limitations

- **Pages are not copied.** Copy them individually with the duplicate action on
  a page, which already handles their attachments.
- **Cycles and modules arrive empty** unless work items are copied as well.
- **Copied descriptions need the Live server.** When work items are copied,
  the API sends each copied description to Live, which rebuilds the document
  state the editor opens; duplicating a page does the same. The API finds Live
  through `LIVE_BASE_URL`. The Helm chart and, from Hangar 0.9.10, the Compose
  file and the all-in-one image set it. While it is unset the step is skipped
  without an error and the copy reports `work_items:descriptions-not-reconverted`.
