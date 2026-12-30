<!--
Copyright (c) 2026-present Maciej Szymczak and contributors
SPDX-License-Identifier: AGPL-3.0-only
See the LICENSE file for details.
-->

# Copying a work item with its sub-work items

**Make a copy** in a work item's menu opens the create dialog filled in from
that work item. When the work item has sub-work items, the dialog also shows
**Copy sub-work items too**, with their number. The switch is on; turn it off to
copy only the work item itself.

This makes any work item usable as a model: keep one onboarding or release
checklist in the project and copy it whenever the work starts again.

It is on for every instance. There is nothing to switch on.

## What a copied sub-work item contains

| Copied                                                                   | Starts fresh                      | Not copied                                         |
| ------------------------------------------------------------------------ | --------------------------------- | -------------------------------------------------- |
| Title and description, with its images                                   | State: the project's default      | Cycle and modules                                  |
| Priority, labels, estimate                                               | Start and due date: empty         | Links, attachments, comments, reactions, work logs |
| Work item type and custom property values                                | Number, creation date and creator | Relations to other work items                      |
| Assignees who can still hold work in the project (role Member or higher) | History                           | Its own sub-work items                             |

- The order stays as in the original, by creation date and in manual order.
- Only the sub-work items the original lists are copied: archived and deleted
  ones, drafts and items of other projects are left out.
- People who can no longer hold work in the project are left out. A message says
  how many assignments that concerns.
- A type that the project no longer offers becomes the project's default type.
- A copy can include at most 100 sub-work items. With more, the switch is
  disabled and only the work item itself can be copied.
- The copy stays in the same project.

The copy and its sub-work items are saved together. If something fails, nothing
is saved, and the dialog keeps what was entered.

Each assignee is notified about each sub-work item, and history and webhooks
work as for a work item created by hand. People mentioned in a copied
description are not notified again.

## Images

Every copy gets its own files, so deleting the original does not affect them.
The files are copied in the background, at most 50 for one copy. A work item
whose images would exceed that number keeps showing the files of the original.
Copied files do not count against the upload limit of the person copying.

## Limit per person

One person can make 30 copies with sub-work items an hour. Above that nothing is
saved, and the dialog keeps what was entered and says how long to wait. Copies
without sub-work items and ordinary new work items are not counted. The operator
can change the limit with `ISSUE_COPY_RATE_LIMIT`. The Helm chart does not set
it, so Kubernetes installations use the default.

## Workshops

The copied sub-work items take the place of a checklist,
so nothing appears twice. The due dates of checklist items are filled in again
when the new Workshop is scheduled. With the switch off, or when there is
nothing to copy, the new Workshop starts with the checklist chosen in the dialog's
**Checklist** field, which is the default one unless you change it.

A copied sub-work item that is itself a Workshop stays one if all its assignees
are active trainers; otherwise it gets the project's default type. It does not
get the default checklist: a copy contains exactly the announced number of
sub-work items.

## The API

The web application sends `copy_sub_items_from`, the id of a work item in the
same project, when it creates the work item. The public API (`/api/v1/`) ignores
the field.

### Repeating a create

If the connection drops while a work item is being created, the dialog cannot
tell whether it was saved. **Save** can be pressed again: the work item, its
checklist and its copied sub-work items are created once. This holds for every
work item created in the dialog, copied or not.

For this the web application sends an `idempotency_key`, a UUID, with the create.
The key counts for one person in one project:

| Request                                                           | Answer                                                                                             |
| ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| The first one with this key                                       | `201` and the work item                                                                            |
| Another one with the same key                                     | `200`, the work item as it is now and `"already_created": true`. Nothing in the request is applied |
| Another one, but the work item has been deleted or archived since | `409` with a message that names nothing of the work item                                           |
| A key that is not a UUID                                          | `400`                                                                                              |
| No key                                                            | A new work item every time                                                                         |

A create that was refused leaves its key free. If the form was changed between
the attempts, the dialog saves the changes as an edit of the existing work item.
The checklist and the choice of copied sub-work items are the exception, because
they are read only when a work item is created: the dialog says that they stay as
they were.

The key is stored with the number of the work item (`issue_sequences.create_key`).
It stays there after the work item is deleted and goes away with the project. The
public API ignores the field.

Three limits:

- If the message broker is down at the first create, the work item is saved, but
  its history, webhooks and notifications are not sent, and the repeat does not
  send them either.
- The key works only when both attempts reach a version that knows it, so not
  across an upgrade from 0.9.19 or a rollback to it.
- If the trainer of a new Workshop is changed between the attempts and no
  assignee is entered, the first trainer stays assigned.
