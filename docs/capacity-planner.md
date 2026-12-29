# Planning workshops

A plan stores requirements without reserving a trainer. You can search before
a Workshop work item exists. New plans default to a four-hour workshop with no
preparation or travel buffers; enter the buffers needed for the actual session.

Reserve a candidate for 72 hours when the time still needs agreement, or schedule
it directly. Scheduling requires an existing Workshop work item or one created
from the planner. Creating the work item does not book the trainer until the
session is confirmed. A failed confirmation retains the work item and any hold.

While a reservation is active, the plan name and its work item can change without
releasing the time. Changing its duration, buffers or eligible trainers requires
releasing the reservation. New plan and Saved plans preserve existing holds.
The saved-plan list distinguishes creation/update dates from session and expiry
dates.

Scheduling appends one session, assigns its trainer, and consumes the reservation
atomically. A trainer who is not yet an assignee must be able to hold work in the
Workshop's project — an active project member with at least the Member role.
Otherwise scheduling is refused with `409`, names them in
`unassignable_trainer_ids`, and leaves the reservation in place: adding somebody
to a project is a decision for a person. Repeated requests with the same
idempotency key return the same session, and only to somebody who may still
schedule in that project (Member or above). The key cannot be reused for a
different request. No Google invitations are sent.

A trainer's block is the session plus its preparation and travel before, and
travel after. Each buffer is at most a day, so a block can begin two days before
its session and end a day after it; every conflict check covers that whole
reach.

Archiving and deleting a Workshop mean different things.

- **Archiving** puts completed work away, by hand or by the project's
  automation, and does not rewrite what happened. Sessions that have started,
  including one still in progress, stay in the ledger, the workload and the
  training report, and their calendar events stay. Sessions that have not
  started stop taking the trainer's time and their invitations are withdrawn.
  Restoring the Workshop from the archive gives those sessions their time and
  their invitations back; ended sessions are left as they are.
- **Deleting** removes the Workshop. None of its sessions takes anybody's time
  or counts as Hangar delivery in the ledger, the workload or the training
  report, past ones included: a deleted work item is purged after the retention
  period, and a report must not count training whose record is about to
  disappear. Invitations for sessions that have not ended are withdrawn; the
  calendar events of sessions already delivered stay. A recognized training
  invitation that was linked to one of its delivered sessions is no longer
  absorbed by that link, so from the deletion on it counts as external training,
  like any recognized invitation with no Workshop behind it.

The calendar reconciler never changes an invitation whose session has ended.

The Workshop picker searches by name, by reference (`NET-12`) and by number (`12`
or `#12`). It offers only Workshops in projects where the requester is Member or
above, because scheduling refuses anything less, and never archived or deleted
ones.

Saved plans are listed newest first in pages: `limit` (default 50, at most 100)
and `offset`. The response carries `results`, the total `count`, and
`next_offset` (`null` on the last page).

Expired reservations block nobody from the moment they expire; a daily task also
marks them released, so a plan's history shows them as let go.

Booking checks fresh Google availability, working hours, existing workshops and
holds. A connected calendar that cannot be verified prevents new bookings.
Google can change after verification; Hangar does not lock external calendars.

The planner offers times only for trainers whose calendar it can read right now.
A trainer who has connected none returns no busy time at all, which is not a free
week but an unreadable one, so their booking hours are never offered as candidate
slots; the planner names them and says why instead. The same applies while a
connected calendar is stale, rate limited or unverifiable.

Booking enforces the same rule rather than trusting the client. A hold or a
direct schedule for a trainer with no connected calendar, or with a connection
but no calendars selected, is refused with `409 calendar_not_connected`: retrying
cannot help and only that trainer can resolve it. A connected calendar that
cannot be verified right now stays `503 availability_unverified`, which a retry
can clear.

Each trainer connects their own Google account, and availability is read with
that trainer's credential. Sharing a calendar with a coordinator in Google
therefore changes nothing here: Hangar never reads one person's calendar through
another person's connection, and nobody can connect on a colleague's behalf.

Migration ext.0027 adds nullable session origins and booking-operation records.
Existing plans and sessions remain valid. Old clients retain the hold/schedule
API; new clients can PATCH title/issue_id during a hold and schedule a candidate
directly using an idempotency key. Apply migrations before deploying the new API.

## Which projects hold Workshops

A project offers the Workshop type only if it opts in, from **Project settings →
Work item types → Enable Workshops**, and only its administrators decide —
together with any workspace administrator who belongs to the project, which is
the platform's rule for every project setting.

It used to arrive in every project the moment anybody in the workspace became a
trainer, which put a training-specific type in the picker of projects that have
nothing to do with training. Nothing adds it on its own any more: not becoming a
trainer, not creating a project, and not importing training from the calendar,
which now refuses a project that has not opted in rather than switching the type
on for it.

The opt-in is the project's own link to the type, which is where project-scoped
availability already lives. A project without it cannot hold a new Workshop by
any route — the picker omits it, and creating a work item of that type is
refused by the server.

Turning Workshops off is refused while the project holds any, because they would
be left as work items of a type their own project no longer offers. Move or
retype them first.

When this was introduced, projects that already held a Workshop kept the type;
every other project stopped offering it and can turn it back on.

## Who a workshop belongs to

A Workshop carries three member properties: **Sales**, **PM** and **Trainers**.
They are provisioned with the type, and they are ordinary properties — a
coordinator edits them in the work item, renames them, reorders them, marks them
required. What they cannot do is remove one, because the product reads them: each
carries a `system_key` (`workshop_sales`, `workshop_pm`, `workshop_trainer`), so
renaming the column to anything at all leaves the planner, the checklists and the
calendar import still able to find the trainers. Deleting one is refused with
`system_property`; the settings screen marks them "built in".

Only the trainer property has consequences, because delivery is what takes time:

- **Sessions start from it.** A session that does not name its own trainers gets
  the ones this property names; a session may still override them, which is what
  a training split between two people over two days needs.
- **The checklists read it.** A template item assigned to "the workshop's
  trainer" resolves to the people named here.
- **Naming somebody assigns them.** The ledger, the planner and the schedule
  editor all ask the work item's assignees who is delivering it, so naming a
  trainer adds the assignment rather than teaching each of those about a new
  field. That includes a new Workshop: naming the trainer in **Trainers** and
  leaving **Assignees** empty is enough to create it. Somebody who cannot hold work in the project is reported back instead,
  which is a decision for a person and not something to paper over.
- **Dropping somebody leaves the assignment alone.** They may still hold subtasks
  of that workshop, and quietly unassigning them would lose that silently.

The calendar import fills the property from the invitation, including the second
trainer of a training two people run, and a later import of the rest of the same
training joins them rather than replacing what is there.

A Workshop created before these properties existed has no values in them. It
falls back to its assignees everywhere the trainers are asked for, so nothing
changes for it until somebody edits the property.

## Workshop checklists

A workspace administrator defines checklist templates in **Settings → Workshop checklists**.
Each template is a named, ordered list of subtasks; a workspace may keep up to twenty
templates of up to thirty items each. One template may be marked as the default.

Each item carries a title, an optional description, an assignment rule and a due date
relative to the workshop: a number of days from 1 to 365 with a choice of **days before**
or **days after**, or **on the day**, which takes no number. A new item starts as 7 days
before. An empty or out-of-range number is pointed out when the template is saved, and
nothing is saved until it is corrected.
The assignment rule is one of: nobody, a specific person, the workshop's own trainer, or
whoever holds a **workshop role**. The trainer rule resolves when the template is applied,
against the Workshop's active trainer assignees, so one template serves every trainer. A
person who is not an active project member able to hold work is skipped rather than
assigned, and the response names them.

**Workshop roles** are defined in the same screen: a role is a standing job in running a
workshop — streaming, feedback, materials — and the people who currently do it. A template
names the role, so when the rota changes an administrator edits the role once instead of
every template that mentioned the departing person. A role holds up to 25 people and a
workspace up to 30 roles; only workspace administrators change them.

Applying an item in role mode assigns everyone who currently holds that role, so
responsibility is visible and the holders settle it between themselves. A role nobody holds
yet leaves the subtask unassigned rather than failing — an empty rota is a staffing
question, not a reason to refuse the whole checklist. Deleting a role releases every
checklist item that named it back to unassigned; the items themselves are never deleted.

Applying a template creates the subtasks under the Workshop work item, each as an ordinary
child work item with its own history entry, webhook event and first description version.
The subtasks are created last item first, because lists show the newest work item on top:
lists read in the order of the template, by creation date and in manual order alike, and
the first item has the highest number. The sub-work items of a Workshop can also be ordered
by due date, with tasks that have none at the end.

**The people get told, once.** The history of each subtask names its assignees, and they
follow it from then on. A person who gets several subtasks from one checklist receives one
notification with their number, on the Workshop, and one entry in one email that lists the
tasks. The person applying the checklist is not notified. This holds for every route that
applies a checklist. The inbox filter "Assigned to me" includes it.

The subtasks appear in their assignee's **Your work** and in the workspace view
**Assigned**, which show sub-work items unless the person has saved a different display
setting in that browser. The same goes for **Created** and **Subscribed**.

Application is idempotent: an item is skipped
when the Workshop already has a subtask of that name or a subtask created from that item,
even one renamed since, so applying the same template twice adds nothing and applying it
again after the template gained an item adds only that item. Two applications to the same
Workshop at once are serialized on the Workshop. Only Workshop work items accept a
checklist.

**The person who creates the Workshop chooses its checklist.** The work item dialog shows a
**Checklist** field as soon as the type is Workshop and the workspace has templates: the
default template is preselected and named as the default, the other templates and **No
checklist** follow. Under it stand the number of tasks and when the first is due; **Show
tasks** lists each with its day and who gets it, and with its calculated date where the
session is already known, as in the planner. The same field is in the dialog that the
planner's **Create workshop** opens, in **Import from calendar** (one choice for all selected
trainings), when an existing work item's type changes to Workshop, and when a draft is moved
to a project. The choice is part of the one request that creates the Workshop, so exactly
that checklist is added and nothing on top of it. If somebody deleted the template in the
meantime, nothing is created and the dialog asks for another choice. Every workspace member can read the templates; only workspace administrators change them. A copy
that brings its own sub-work items gets no checklist, and the field says so.

After a Workshop is created, imported or made from a draft, the application says how many
tasks were added and how many of them are due today because their day had passed, names the
people the checklist had to leave out, and says so when the checklist could not be added. After a type change it says only that the work item was
updated; the tasks then stand among its sub-work items. While the list of templates cannot
be loaded, the field gives way to a notice that the default, if there is one, applies, with **Retry**.

**Without a choice the default template applies.** That is so for the public API
(`/api/v1/`) and for accepted intake items, which have no such field, and for a workspace
whose templates could not be loaded. In the application's own API the field is
`checklist_template_id`: absent means the default, `null` none, an id that template only; an
id that is unknown, deleted or of another workspace is refused with status 400 and nothing is
created. Applying a checklist is best effort: with no default template, with the capacity
feature off, or when applying fails, the Workshop is still created and the failure is logged. It is never applied to an item in
intake triage, nor on behalf of anyone below a project member; an accepted intake Workshop
gets it on acceptance.

The interface has no button that adds a checklist to an existing Workshop. The application's
API has an endpoint for it (`POST …/work-items/<id>/apply-checklist/`, optionally with
`template_id`); because application is idempotent, it adds only what is missing.

**Due dates follow the workshop until somebody sets one.** The day offset is counted in
calendar days of the project's time zone, so that offsets spanning a daylight-saving change
land on the day people expect; a project without a usable zone falls back to the zone of the
workshop's active trainer with the lowest profile id (their Google calendar's zone when
connected, else their profile's), then UTC. The API stores the days as one signed number,
`offset_days`: negative for before the workshop, zero for the day itself, positive for after.

- **Before and on the day** (a negative offset, or 0) count from the first day: the day the
  earliest session starts, whatever order the sessions are listed in.
- **After** (a positive offset) counts from the last day: the day the last session ends. A
  session that ends at 00:00 belongs to the day before. For a training on 10 to 12 May, "1 day
  after" is 13 May. Up to 0.9.17 it was counted from the first day; a Workshop dated by an
  earlier release changes when its days next change.
- **A day that has already passed becomes today**, in the same time zone, as long as the
  workshop is not over (today is not later than its last day). This holds when a Workshop is
  scheduled or moved, and when a checklist is added to a scheduled one. For a workshop that is
  over, entered or imported afterwards, the tasks keep their real days. The offset stays
  stored, so a later move counts again.

A Workshop exists before it has a date, so subtasks created at that point have no due date;
scheduling the workshop fills them in, and rescheduling moves them. A date moves only when the
day it is counted from does: changing the trainer or the hours, or adding a later day, does not
turn an overdue task into one due today. For the same reason a new time zone of the project
corrects the dates only when the workshop's days next change. Left alone are:

- **Dates set by hand.** Each subtask records who set its due date (`due_date_source`):
  `system` while the checklist sets it, `manual` from the moment a person changes it, whether
  in the work item, through the public API, or by dragging it on the timeline. Clearing the
  date counts as a change. A `manual` date is never overwritten.
- **Finished subtasks**, completed or cancelled. A reopened one keeps its date until the
  workshop's days next change and then follows them again.

Removing the schedule clears the `system` dates of unfinished subtasks; the next schedule sets
them again. After saving, the schedule editor and the planner say how many subtasks got another
due date and how many of those are due today because their day had passed. The API answers the
same in `checklist_dates` (`changed`, `due_today`).

Every date the checklist moves is recorded in that subtask's history as a due date change by
the person who moved the workshop. Everyone who holds or follows a subtask whose date
changed gets one notification for all of them, with the number of their tasks; the email lists
them with their new dates, or as having no due date. Somebody who also follows the Workshop
itself, such as its trainer, gets the notification about the new schedule besides. If another
change follows before the email is sent, one email lists the tasks of both, with the dates that
hold then. The person who moved the workshop is left out.
Editing or deleting a template leaves the subtasks it has already created untouched.

Migration `ext.0040` adds `due_date_source`. A subtask created before it cannot say who set
its date, so a subtask that has no due date yet is marked `system` (the checklist would have
filled it in on scheduling, as before) and one that has a date is marked `manual`, which
leaves every existing date where it is. A checklist date set before the upgrade therefore no
longer follows its workshop when the workshop moves. Migration `ext.0041` gives the column a database default
(`manual`), so the previous release, which does not know it, can still create checklist
subtasks after a rollback by images alone.

Migrations `ext.0030` and `ext.0031` add the template, item, origin and role tables and
their audit actions. Existing workshops are unaffected; a workspace with no templates
behaves exactly as before.

## Timezones and workload

Booking hours follow the connected primary Google calendar's IANA timezone. Without
that connection they follow the trainer's Hangar profile. The last successfully
read Google timezone remains in use during provider outages; disconnecting returns
to the profile timezone. Calendar metadata refreshes at most once per day during an
uncached availability read. Existing weekly hours retain their local clock values;
the previous capacity-specific timezone override no longer applies.

The viewer's profile timezone determines week boundaries, displayed candidate dates,
and morning/afternoon filters. Weeks and days spanning daylight-saving transitions
use calendar boundaries rather than fixed 24-hour arithmetic.

Team workload counts distinct Workshop items and sessions with delivery overlapping
the selected week. Delivery and preparation/travel minutes are clipped to that
period and summed per assignment, including work outside booking hours. Concurrent
assignments therefore remain visible as separate commitments. Active, unexpired
reservations are separate from scheduled delivery. Aggregate workload exposes no
restricted work-item names. The existing occupancy metrics remain available for
backwards compatibility and continue to measure overlapping booking hours.

Migration `0028_calendar_primary_timezone` adds nullable refresh metadata and an
initially empty Google timezone. Existing connections populate it on their next
uncached calendar read.

## Booking hours and blocking calendars

A new trainer is assumed bookable **09:00-17:00 and 19:00-22:00 on weekdays** --
a working day and an evening, with the late afternoon left out. The single
09:00-22:00 block this replaces gave everybody thirteen unbroken hours and made
the planner look as though the whole team was free every evening. A trainer sets
their real hours on My capacity; what the default has to be is closer to true
than a block nobody works. When the default changed, trainers who had never saved
their hours were moved onto it, and only those: the revision counter is what
tells an untouched schedule apart from somebody who chose those hours on purpose.

Blocking calendars are the trainer's own. A **shared training calendar cannot be
one of them**: it carries everybody's training, so choosing it would block this
trainer's week with other people's workshops, while their own trainings are
already blocked by recognition, from their own invitations. Such a calendar is
marked in the list, cannot be ticked, and is refused by the API with
`training_calendar_not_blocking` -- the check belongs on the server because the
list is only the polite half of it.

The chosen calendars are stored encrypted with `CALENDAR_TOKEN_ENCRYPTION_KEYS`.
The list marks a calendar chosen when its ID is one of those decrypted IDs, and
availability asks Google about the same IDs, so the marks always show what
availability uses. A change of `SECRET_KEY` (for example
`HANGAR_ROTATE_SECRET_KEY=1` on upgrade) keeps the choice. A stored ID that no
configured key can decrypt is not marked.

The rest of the list starts folded. A Google account carries holidays, birthdays,
subscribed calendars and whatever a colleague once shared; the ones that answer
"when am I busy" are the primary calendar and whatever the trainer has already
chosen, so those are shown and the rest sit behind **Show N more calendars**.

## Recognizing training invitations

Workspace administrators configure **Team capacity → Training calendar rules**.
A rule names one calendar, and every event on it counts as a training. Calendar
identifiers are encrypted using the existing calendar encryption key; only
workspace administrators can read or change rules. No organization-specific
identifiers belong in repository files.

Whose training it is comes from the trainer's own copy of the invitation, not
from the shared calendar's guest list -- a shared calendar normally hides that,
and Google hides it from the API too. The full mechanism, the measurements behind
it and the design that it replaced are in
[training recognition](capacity-training-recognition.md); that document is the
reference for this subsystem.

Each trainer then opens **My capacity → Allow training calendar access**. This
separate consent adds `https://www.googleapis.com/auth/calendar.events.readonly` to
the existing read-only connection. Configure that optional scope on the Google OAuth
consent screen before using this feature. Existing connections keep their original
permissions until the trainer opts in. An administrator's rule grants no Google
permissions, and nobody can grant this consent on a trainer's behalf: a trainer
who has not granted it is reported as such rather than as having run no training.
Disconnecting Google removes the connection and indexed caches.

Accepted invitations count as confirmed external training; tentative and
unanswered invitations count separately as pending. Both block booking. Declined
and cancelled invitations are ignored. Recurring instances are expanded and are
distinguished from one another, and all-day end dates are exclusive in the source
calendar timezone.
Two reads with different field masks serve this. The rule's calendar is asked
for times and titles, which is safe because every event on it is a training. The
trainer's own calendar is asked for times and their own response only -- no title
and no description of a private meeting is ever requested from it, which is a
stronger guarantee than discarding one. No attendee list or organizer address
appears in any response.

Successful reads are cached for five minutes. Last-known results can be displayed
for up to one hour with an unverified status. New holds and scheduling always require
a fresh read of all configured sources. Missing consent, inaccessible calendars and
provider errors therefore block new bookings until resolved; they are never treated
as free time. Remove an obsolete rule in Team capacity when that source no longer
applies to this workspace.

**Your recognized training invitations** in Team capacity lets a trainer explicitly
link an invitation to an overlapping Workshop session they deliver and can access.
The linked invitation continues to block time but no longer adds external delivery
minutes. Unlinking restores its external workload. No fuzzy title matching or automatic
Workshop creation is performed. If a linked session no longer assigns that trainer
or no longer overlaps the period, the invitation counts again. No Google events or
invitations are created or modified.

Migration `0029_google_training_rules` adds encrypted identity/configuration fields,
per-connection opt-in, and explicit invitation/session links. Deploy the API and
apply migrations before enabling rules in the frontend. Existing workspaces without
rules retain free/busy-only behavior.

Session updates accept each existing session's `id` and preserve that row, its plan
origin and invitation links, including when sessions are reordered. IDs must be
unique and belong to the edited Workshop. Removing a session removes its links;
legacy clients that omit IDs retain the replace-all behavior.

Editing a Workshop's sessions requires the same project role as editing the work
item itself, and scheduling from the planner now requires it too: workspace
membership alone was enough before, so a project guest could place sessions and
assign a trainer through the planner while the work-item route refused them.

Reading a Workshop's sessions follows the work item's own guest rule: a guest of
a project that does not show guests every work item sees the sessions only of
the Workshops they created.

Session edits are refused when they collide. Submitted sessions are checked
against each other and against other workshops and live reservations for the
same trainer; the Workshop's own stored sessions are ignored, since they are
being replaced. This is the database question the planner already asks, not a
Google read -- editing a Workshop has never contacted Google and does not start
now. Google availability remains the planner's concern, at the point where time
is actually taken. Consecutive sessions, the ordinary multi-day case, are
unaffected.

Importing a training from the calendar deliberately does not perform this check:
it records what the calendar already says is happening, so refusing an overlap
there would refuse to reflect reality.

Changing a Workshop's sessions is recorded in the work item's history under the
field `workshop_schedule`: scheduling it, rescheduling it and removing the
schedule each add one entry, by the person who did it, with the sessions before
and after as text in the workshop's time zone (for example
`2027-01-12 09:00–13:00 (Europe/Warsaw)`; the zone rule is the checklist's, see
above). Saving the same sessions again adds nothing. Subscribers are notified as
for any other change. The schedule editor and the public API go through the same
service (`plane.ext.services.workshop_schedule`), so both validate, collide, sync
to the calendar, move checklist dates and record history the same way. A session
booked in the planner adds the same entry, with every session before and after
the booking; replaying a booking adds nothing.

### Schedule refusals

Both schedule routes, the app's and the public API's, answer a refused schedule
with the same body:

```json
{ "error": "Session 2 may not exceed seven days.", "code": "too_long", "params": { "session": 2 } }
```

`error` is the English sentence, unchanged from earlier releases. `code` is stable
and is what a client should branch on; `params` holds the values the sentence
names. Session numbers count from 1 in the order the sessions were sent.

| Status | `code`                 | `params`             | `error`                                                              |
| ------ | ---------------------- | -------------------- | -------------------------------------------------------------------- |
| 400    | `not_workshop`         | —                    | Only Workshop work items may be scheduled.                           |
| 400    | `no_trainer`           | —                    | A Workshop requires at least one trainer.                            |
| 400    | `inactive_assignee`    | —                    | Every Workshop assignee must be an active trainer.                   |
| 400    | `session_count`        | `max`                | A Workshop requires between 1 and 50 sessions.                       |
| 400    | `invalid_session`      | `session`            | Session N must be an object.                                         |
| 400    | `invalid_range`        | `session`            | Session N requires a valid timezone-aware range.                     |
| 400    | `too_long`             | `session`            | Session N may not exceed seven days.                                 |
| 400    | `invalid_buffer`       | `session`, `field`   | Session N: FIELD must be an integer. / … must be between 0 and 1440. |
| 400    | `session_no_trainer`   | `session`            | Session N requires at least one trainer.                             |
| 400    | `invalid_trainer_id`   | `session`            | Session N contains an invalid trainer ID.                            |
| 400    | `trainer_not_assignee` | `session`            | Every trainer in session N must be an active Workshop assignee.      |
| 400    | `invalid_session_id`   | `session`            | A session ID must be a UUID.                                         |
| 400    | `unknown_session`      | —                    | Session IDs must be unique and belong to this Workshop.              |
| 409    | `same_trainer_twice`   | `first`, `second`    | Sessions N and M put the same trainer in two places at once.         |
| 409    | `double_booked`        | `session`, `trainer` | Session N collides with something already booked for NAME.           |

The web schedule editor words these itself from `code`, and falls back to
matching `error` for a server that sends no code.

## Workshop rules

Two rules hold for a Workshop on every route that creates or edits a work item —
the app (intake and publishing a draft included) and the public API — with the
same errors:

- A Workshop has at least one assignee, and every assignee is an active trainer
  of the workspace (`assignees`: "A Workshop requires at least one trainer." /
  "Workshop assignees must be active trainers.").
- A scheduled Workshop keeps its type (`type_id`: "Remove the workshop schedule
  before changing its type.").

The assignee rule is checked when a work item becomes a Workshop or its
assignees change, not on every edit. A trainer who is suspended later leaves
their Workshops non-compliant, and those can still be renamed, moved between
states or commented on; the next change of assignees has to settle it. Scheduling
still requires every assignee to be an active trainer.

Copying a project keeps a Workshop's assignees only where they are members of
the copy. A copied Workshop left without an active trainer among them would break
the assignee rule, so it is copied as a Task instead, without the Workshop's own
property values; its subtasks, dates and remaining assignees stay. The copy job
counts these as `workshops_retyped`.

An intake submission is the exception until it is accepted. Whoever submits it —
often a guest — cannot be expected to pick a trainer, so a Workshop in intake
triage is not held to the assignee rule and gets no checklist. Accepting it
applies the rule (assign a trainer first, or acceptance is refused with the
`assignees` error) and then the default checklist, created as the person who
accepted it.

Reservations and saved plans are capped per person per workspace
(`CAPACITY_MAX_ACTIVE_HOLDS_PER_USER`, default ten; `CAPACITY_MAX_PLAN_DRAFTS_PER_USER`,
default fifty). A reservation removes a trainer's time from circulation for
seventy-two hours, so the number one person may hold at once is a direct limit
on everybody else's ability to book, and nothing bounded it before. Expired
reservations hold nothing and do not count.

Taking or spending a reservation is throttled with the same limits as the
capacity ledger, and shares its budget on purpose: both read Google before
deciding anything, so a caller who only ever receives conflicts still spends the
quota the ledger's throttle exists to protect.

## Scheduling through the public API

A Workshop's sessions can be read, replaced and removed with an API token
(`X-API-Key`):

```
GET    /api/v1/workspaces/<slug>/projects/<project_id>/work-items/<issue_id>/workshop-schedule/
PUT    /api/v1/workspaces/<slug>/projects/<project_id>/work-items/<issue_id>/workshop-schedule/
DELETE /api/v1/workspaces/<slug>/projects/<project_id>/work-items/<issue_id>/workshop-schedule/
```

The deprecated `.../issues/<issue_id>/workshop-schedule/` prefix answers the same
way. The endpoint goes through the schedule editor's service, so it takes the same
body, gives the same answer and has the same effects: the body is
`{"sessions": [...]}` (or one session object), each session with a timezone-aware
`starts_at` and `ends_at`, optional `preparation_minutes`,
`travel_before_minutes` and `travel_after_minutes` (0–1440) and optional
`trainer_ids` (active Workshop assignees; without them a session gets the
Workshop's trainers). A session with an `id` updates that session, one without is
new, and sessions not named are removed. The response is the schedule as the app
reads it, sessions with their `calendar_sync` included.

- **Who may.** GET: project admins, members and guests. A guest of a project that
  does not show guests every work item reads only the Workshops they created;
  any other answers 404, as the work item itself does. PUT and DELETE: project
  admins and members; a guest gets 403, as does anybody outside the project.
- **404.** Capacity planning off (`ENABLE_GOOGLE_CALENDAR_CAPACITY`), the project
  not offering Workshops, a work item that is not a Workshop, one from another
  project or workspace, and GET of a Workshop with no schedule all answer
  `404 {"error": "The requested resource does not exist."}`. A request for
  another workspace's project is refused by project membership (403) before the
  work item is looked up, so neither answer says whether it exists.
- **400 and 409.** An invalid schedule answers 400 and a collision 409, both as
  `{"error": "<message>", "code": "<code>", "params": {...}}` with the editor's
  messages and codes (see "Schedule refusals"). Nothing is written when either
  is returned.
- **Effects.** A successful PUT or DELETE syncs the calendar, moves the
  checklist's dates (a DELETE clears them), adds the `workshop_schedule` history entry (which notifies
  subscribers) and writes the capacity audit entry, exactly as the editor does.
  Neither sends a work item webhook of its own; the app's editor does not either.
  Sending the same sessions again is answered 200 and adds no history.
  The answer to a PUT also has `checklist_dates`: `changed`, how many checklist
  subtasks got another due date, and `due_today`, how many of those are due today
  because their own day has passed.
- **Limits.** Requests count against the API token's rate limit
  (`API_KEY_RATE_LIMIT`), like every other public API call.

The published OpenAPI schema leaves out `PUT` operations on every path, this one
included; GET and DELETE are listed under "Work Items".

## Materializing recognized training

The ledger reads Google on every request, which is right for a week and
impossible for a quarter: Google will not serve a roster's month in one request,
and an event listing refuses a window holding more than two thousand events. A
background sweep therefore records what it recognizes, and reporting reads only
that record.

Enable it with `ENABLE_GOOGLE_TRAINING_MATERIALIZATION=1`, which has no effect
unless Google Calendar capacity is enabled as well. The sweep covers a rolling
window — ninety days back and one hundred and eighty forward by default,
configurable — snapped outwards to whole months so its boundary does not shift
daily. The window is how far back the sweep re-reads, not how much history is
kept: older occurrences are left alone, because a report about last year is what
the record exists to answer.

Sweeping is keyed on the rule's calendar rather than on each trainer. A rule
names a shared calendar, so every consenting trainer would read an identical
event list from it; one read per calendar is fanned out in memory against each
consenting trainer's own verified address. Consent is unchanged by this: an
occurrence is still only recorded for a trainer who has granted the training
scope themselves.

A pass every quarter hour asks Google only for what changed since the last
success, with a short overlap so an event updated mid-pass is not missed. Such a
pass may never conclude that an invitation disappeared: an event moved outside
the window no longer matches the time filter, so an empty answer means "nothing
changed", not "everything is gone". A full rescan runs daily and is the only
pass permitted to retire an occurrence by absence. Cancellations do not wait for
it — a cancelled invitation is matched by its own occurrence key and retired
immediately, because a cancelled training that goes on blocking a trainer is
what somebody plans staffing around.

Calendars are handed to workers by lease, so two dispatchers divide the work
rather than sweeping the same calendar twice. A lease that expires is
reclaimable, which is what makes a worker dying mid-sweep self-healing. A Google
failure is recorded on the calendar's own row and backs off there; it never
discards what was already known, because stale rows with an honest freshness
marker beat an empty table. Retired occurrences are deleted after a grace
period; nothing else is ever pruned.

Event titles are requested on this path only, through a separate client method.
The live availability path keeps running without them, so no event summary
reaches its cache or any of its responses. A title is kept only for an event
that already matched a rule — organizer and attendee both — and is stored
encrypted with the same key material as the rest of the calendar configuration.

## Importing calendar training as Workshops

Training planned in the calendar blocks time and counts in the report, but it is
not a work item, so nothing can be attached to it: no checklist, no status, no
client contact. **Import from calendar**, in the sidebar's capacity entries,
lists recognized trainings that have no linked session, and creates a Workshop
work item for the ones an administrator selects.

It is a sidebar entry of its own rather than a section of Team capacity, and it
appears only to workspace administrators, because the listing carries calendar
titles that the rest of the product deliberately does not show. With five
capacity entries it is often folded under **More** at the foot of the workspace
section.

A training is listed once however many trainers it has, and importing it creates
one work item, its schedule and one session with **every** trainer on it,
assigns them all, and links each trainer's invitation to that session in one
transaction. Selecting any trainer's row imports the whole training: importing
half of it would leave the other half to become a second Workshop later.

A trainer who cannot hold work in the chosen project is left out and stays
listed. Once they join the project, importing that row again puts them on the
Workshop that already exists rather than creating another. The link
is what stops the training being counted as delivery and as external training at
the same time. "Not yet imported" means the invitation has no link — never a
work item with a similar name; no title matching is performed.

The calendar title becomes the work item's name. Without one, the rule's label
and the date are used. A trainer who is not an assignable member of the chosen
project is reported rather than imported unassigned, and one such row does not
stop the rest of the batch. Importing is administrator-only, and still requires
a seat in the target project.

## Filtering the team ledger

Team capacity draws several kinds of commitment at once, and the question being
asked is usually about one of them. **Only training** narrows the timeline to
booking hours and recognized training in a click; the individual toggles are
there because "why is this person unavailable" is usually answered by a
different layer. Working hours are always drawn, since they are the canvas the
rest sits on. The selection lives in `?layers=`, so a narrowed ledger can be
pasted into a message like any other link.

The rail shows Monday to Friday. Training runs on weekdays, and two dead tabs
took a seventh of a row whose whole job is the week's shape; **Show weekends**
brings Saturday and Sunday back, because a weekend course is a real thing, it is
simply not what the rail is scanned for. Like the layers, the choice lives in the
URL (`?weekends=1`), so a link to that Saturday carries the weekend with it.

Where a training's title has been recorded, the timeline names it. The title
comes from the sweep's record rather than from a live read -- the availability
path still never asks Google for event summaries, so none reach its cache -- and
is shown only to a workspace administrator or to the trainer looking at their
own week. Everybody else, and any window the sweep has not yet reached, sees the
generic label.

## Training report

**Capacity → Reports** answers how much training a trainer ran over any period
up to four hundred days. It reads the materialized record and the workshop
sessions, and makes no call to Google — which is the whole reason the record
exists.

Per trainer it reports distinct Workshops, sessions, delivery minutes and
preparation/travel minutes, and separately confirmed and pending external
training. An invitation linked to a session counts as delivery only, exactly as
in the weekly ledger. Sessions of archived Workshops count as delivery; sessions
of deleted Workshops do not, and a recognized invitation linked to one counts as
external training instead. `export=csv` returns the same figures as a download.

Because the figures come from a record rather than a live read, the response
says how fresh it is: when each calendar was last swept successfully and last
fully rescanned, what window has been collected, and whether the requested range
falls inside it. A trainer whose consent lapsed, or who has never been swept,
is marked and excluded from totals rather than reported as having run nothing.

Migration `0032_training_event_materialization` adds the occurrence record and
the sweep bookkeeping. It is additive and backfills nothing; a workspace that
never enables materialization behaves exactly as before.
