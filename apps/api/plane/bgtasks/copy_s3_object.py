# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import logging
import uuid
import base64
import requests
from bs4 import BeautifulSoup

# Django imports
from django.conf import settings
from django.db import transaction
from django.utils import timezone

# Module imports
from plane.db.models import FileAsset, Page, Issue
from plane.utils.exception_logger import log_exception
from plane.settings.storage import S3Storage
from celery import shared_task
from celery.exceptions import Retry
from plane.utils.url import normalize_url_path
from plane.utils.file_asset_permissions import RETIRED_MARKER, can_read_file_asset
from plane.utils.file_asset_upload import (
    UPLOAD_VALIDATION_VERSION,
    UploadError,
    validate_upload_metadata,
)

log = logging.getLogger(__name__)


def get_entity_id_field(entity_type, entity_id):
    entity_mapping = {
        FileAsset.EntityTypeContext.WORKSPACE_LOGO: {"workspace_id": entity_id},
        FileAsset.EntityTypeContext.PROJECT_COVER: {"project_id": entity_id},
        FileAsset.EntityTypeContext.USER_AVATAR: {"user_id": entity_id},
        FileAsset.EntityTypeContext.USER_COVER: {"user_id": entity_id},
        FileAsset.EntityTypeContext.ISSUE_ATTACHMENT: {"issue_id": entity_id},
        FileAsset.EntityTypeContext.ISSUE_DESCRIPTION: {"issue_id": entity_id},
        FileAsset.EntityTypeContext.PAGE_DESCRIPTION: {"page_id": entity_id},
        FileAsset.EntityTypeContext.COMMENT_DESCRIPTION: {"comment_id": entity_id},
        FileAsset.EntityTypeContext.DRAFT_ISSUE_DESCRIPTION: {"draft_issue_id": entity_id},
    }
    return entity_mapping.get(entity_type, {})


def normalise_asset_id(value):
    """The canonical spelling of an asset id ``src``, or None if it is not one.

    Fork (FORK.md row 222): ``uuid.UUID`` also reads upper case, no dashes and
    braces, and the database matches those spellings too. Every step of a copy
    (the charged cost, the copy bound, the rewrite and the removal of uncopied
    images) compares this form, so an image cannot be copied and charged but
    then left pointing at the source because its ``src`` was spelled otherwise.

    Any version: plane.utils.uuid.is_valid_uuid accepts only version 4 and
    would silently drop an uploaded asset whose id is not one.
    """
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError):
        return None


def extract_asset_ids(html, tag):
    """The asset ids the ``tag`` elements of ``html`` embed, canonical spelling."""
    try:
        soup = BeautifulSoup(html, "html.parser")
        # Only uploaded assets carry a UUID src; external image URLs must not reach id__in
        ids = (normalise_asset_id(element.get("src")) for element in soup.find_all(tag) if element.get("src"))
        return [asset_id for asset_id in ids if asset_id]
    except Exception as e:
        log_exception(e)
        return []


def replace_asset_ids(html, tag, duplicated_assets):
    try:
        soup = BeautifulSoup(html, "html.parser")
        replacements = {
            normalise_asset_id(str(asset["old_asset_id"])): asset["new_asset_id"] for asset in duplicated_assets
        }
        replacements.pop(None, None)
        for mention_tag in soup.find_all(tag):
            new_asset_id = replacements.get(normalise_asset_id(mention_tag.get("src")))
            if new_asset_id is not None:
                mention_tag["src"] = new_asset_id
        return str(soup)
    except Exception as e:
        log_exception(e)
        return html


# Get the description binary and description from the live server
def sync_with_external_service(entity_name, description_html):
    try:
        data = {
            "description_html": description_html,
            "variant": "rich" if entity_name == "PAGE" else "document",
        }

        live_url = settings.LIVE_URL
        if not live_url:
            return {}

        url = normalize_url_path(f"{live_url}/convert-document/")

        secret_key = settings.LIVE_SERVER_SECRET_KEY
        if not secret_key:
            log_exception(Exception("LIVE_SERVER_SECRET_KEY is not configured; skipping document conversion"))
            return {}

        response = requests.post(
            url,
            json=data,
            headers={"live-server-secret-key": secret_key},
            timeout=10,
            allow_redirects=False,
        )
        if response.status_code == 200:
            return response.json()
    except requests.RequestException as e:
        log_exception(e)
    return {}


class CopyOutcome:
    """What ``copy_assets`` did with each asset id it was given (FORK.md row 222).

    - ``copied``: ``{"old_asset_id", "new_asset_id"}`` pairs, the return value;
    - ``truncated``: over ``max_copies``; the caller removes them;
    - ``dropped``: the caller may not read them, or their metadata or the
      stored copy does not validate; the caller removes them;
    - ``failed``: a storage error (no ETag, the copy raised or returned
      nothing, the copy cannot be read back); the caller retries, then keeps
      their ``src``;
    - anything else (another entity type, a legacy or unvalidated upload,
      another project, no such asset) is left alone: its ``src`` keeps pointing
      at the source asset, whose reads are authorised per asset.

    ``copies`` lists every copy the task has made, in any attempt, for the
    next retry to carry forward; ``stale`` the earlier copies whose source the
    description no longer embeds, which the last attempt retires.
    """

    def __init__(self):
        self.truncated = []
        self.dropped = []
        self.failed = []
        self.copies = []
        self.stale = []


def copy_assets(
    entity,
    entity_identifier,
    project_id,
    asset_ids,
    user_id,
    *,
    max_copies,
    outcome=None,
    already_copied=None,
    task_id=None,
):
    """Copy the readable description assets ``asset_ids`` onto ``entity``.

    ``max_copies`` bounds the files stored: the request that queued the copy
    was charged for that many (fork, FORK.md row 218), and the description is
    re-read here, so it may have gained images since, or lost some. The bound
    counts every copy stored for this task, in any attempt: ``already_copied``
    (``{old id: new id}`` from earlier attempts of the same task) counts in
    full, whether or not the description still embeds its source, so a retry
    never stores more than was charged, including copies since deleted. Live
    earlier copies whose source is still embedded are reused, not copied
    again; live ones whose source is gone end up in ``outcome.stale``, unless
    the description embeds the copy itself (a run that already completed).
    An earlier copy is accepted only when its row is a validated description
    copy of this entity, made for ``user_id`` by this task (``task_id``, the
    Celery id, kept across retries and stamped on every copy as
    ``CopyTaskId``), so the argument cannot point the rewrite at another file
    or retire another run's copies. ``outcome`` (a ``CopyOutcome``) receives
    the ids not copied, by reason.

    The bound is required (FORK.md row 222): a caller must say how many files
    it may store. Only the task's compatibility path for tasks queued by an
    older release passes ``max_copies=None``, meaning no bound.
    """
    # TODO(next release): with the task's compatibility path gone, refuse
    # ``max_copies=None`` here too (raise), so no caller can copy unbounded.
    outcome = outcome if outcome is not None else CopyOutcome()
    wanted = {normalise_asset_id(str(asset_id)) for asset_id in asset_ids} - {None}
    workspace = entity.workspace
    storage = S3Storage()
    expected_entity_type = (
        FileAsset.EntityTypeContext.PAGE_DESCRIPTION
        if isinstance(entity, Page)
        else FileAsset.EntityTypeContext.ISSUE_DESCRIPTION
    )
    earlier = _earlier_copies(
        already_copied,
        workspace=workspace,
        project_id=project_id,
        entity_type=expected_entity_type,
        entity_identifier=entity_identifier,
        user_id=user_id,
        task_id=task_id,
    )
    # Every earlier copy counts and travels on, deleted or not; only live ones
    # are reused or retired, and never one the description embeds itself.
    outcome.copies.extend({"old_asset_id": e["old_asset_id"], "new_asset_id": e["new_asset_id"]} for e in earlier)
    live = [entry for entry in earlier if entry["live"]]
    duplicated_assets = [
        {"old_asset_id": e["old_asset_id"], "new_asset_id": e["new_asset_id"]}
        for e in live
        if e["old_asset_id"] in wanted
    ]
    outcome.stale.extend(
        {"old_asset_id": e["old_asset_id"], "new_asset_id": e["new_asset_id"]}
        for e in live
        if e["old_asset_id"] not in wanted and e["new_asset_id"] not in wanted
    )
    reused = {entry["old_asset_id"] for entry in duplicated_assets}
    # The description already embeds these copies (a run that completed):
    # they are in place, already counted, and never copied again.
    in_place = {entry["new_asset_id"] for entry in earlier} & wanted
    stored = len(earlier)
    original_assets = FileAsset.objects.filter(
        workspace=workspace,
        project_id=project_id,
        id__in=wanted - reused - in_place,
        entity_type=expected_entity_type,
        is_uploaded=True,
        upload_validation_version=UPLOAD_VALIDATION_VERSION,
    )

    for original_asset in original_assets:
        asset_id = str(original_asset.id)
        if max_copies is not None and stored >= max_copies:
            outcome.truncated.append(asset_id)
            continue
        if not can_read_file_asset(user_id=user_id, asset=original_asset):
            outcome.dropped.append(asset_id)
            continue
        try:
            metadata = validate_upload_metadata(
                raw_name=(original_asset.attributes or {}).get("name"),
                raw_size=original_asset.size,
                claimed_mime_type=(original_asset.attributes or {}).get("type"),
                entity_type=expected_entity_type,
            )
        except UploadError:
            outcome.dropped.append(asset_id)
            continue
        source_metadata = storage.get_object_metadata(original_asset.asset.name)
        source_etag = (source_metadata or {}).get("ETag")
        if not source_etag:
            outcome.failed.append(asset_id)
            continue

        destination_key = f"{workspace.id}/{uuid.uuid4().hex}-{metadata.name}"
        try:
            copied = storage.copy_object(
                original_asset.asset.name,
                destination_key,
                source_etag=source_etag,
                content_type=metadata.mime_type,
            )
        except Exception as error:
            log_exception(error)
            copied = None
        final_metadata = storage.get_object_metadata(destination_key) if copied else None
        if final_metadata is None:
            if copied:
                storage.delete_files([destination_key])
            outcome.failed.append(asset_id)
            continue
        final_type = (final_metadata.get("ContentType") or "").split(";", 1)[0].strip().lower()
        if final_metadata.get("ContentLength") != metadata.size or final_type != metadata.mime_type:
            # The stored copy is not the validated file: never published.
            storage.delete_files([destination_key])
            outcome.dropped.append(asset_id)
            continue
        try:
            # Saved with ``created_by_id``: ``objects.create(created_by_id=...)``
            # is overwritten by ``BaseModel.save`` with the current user, who is
            # nobody in a worker, so the copy would have no creator.
            duplicated_asset = FileAsset(
                attributes={
                    "name": metadata.name,
                    "type": metadata.mime_type,
                    "size": metadata.size,
                },
                asset=destination_key,
                size=metadata.size,
                workspace=workspace,
                entity_type=expected_entity_type,
                project_id=project_id,
                storage_metadata={
                    **final_metadata,
                    "DetectedContentType": (original_asset.storage_metadata or {}).get(
                        "DetectedContentType",
                        metadata.mime_type,
                    ),
                    "ValidatedAt": timezone.now().isoformat(),
                    "ValidationVersion": UPLOAD_VALIDATION_VERSION,
                    "ValidationSource": "validated-description-copy",
                    "CopyTaskId": str(task_id) if task_id else None,
                },
                is_uploaded=True,
                upload_validation_version=UPLOAD_VALIDATION_VERSION,
                **get_entity_id_field(expected_entity_type, entity_identifier),
            )
            duplicated_asset.save(created_by_id=user_id)
        except Exception:
            storage.delete_files([destination_key])
            raise
        entry = {"new_asset_id": str(duplicated_asset.id), "old_asset_id": asset_id}
        stored += 1
        duplicated_assets.append(entry)
        outcome.copies.append(entry)
    return duplicated_assets


def _earlier_copies(already_copied, *, workspace, project_id, entity_type, entity_identifier, user_id, task_id):
    """The entries of ``already_copied`` that are real copies made by this task.

    Deleted copies are included (``live`` False): they were stored, so they
    count toward the bound.
    """
    if not task_id:
        return []
    pairs = {}
    for old, new in (already_copied or {}).items():
        old, new = normalise_asset_id(str(old)), normalise_asset_id(str(new))
        if old and new:
            pairs[new] = old
    if not pairs:
        return []
    genuine = FileAsset.all_objects.filter(
        id__in=list(pairs),
        workspace=workspace,
        project_id=project_id,
        entity_type=entity_type,
        created_by_id=user_id,
        storage_metadata__ValidationSource="validated-description-copy",
        storage_metadata__CopyTaskId=str(task_id),
        **get_entity_id_field(entity_type, entity_identifier),
    ).values_list("id", "is_deleted", "deleted_at")
    return [
        {
            "old_asset_id": pairs[str(new)],
            "new_asset_id": str(new),
            "live": not is_deleted and deleted_at is None,
        }
        for new, is_deleted, deleted_at in genuine
    ]


def retire_copies(new_asset_ids, *, embedded_html):
    """Retire copies a retried task made for images its entity no longer embeds.

    A copy whose own id ``embedded_html`` embeds is never retired, whatever
    the caller says. The row is soft-deleted as the asset endpoints delete an
    asset (``is_deleted``, ``deleted_at``) and marked ``RetiredBy`` in its
    storage metadata, which the restore endpoints refuse.

    Rows only: run it in the transaction that holds the entity row and read
    ``embedded_html`` there (FORK.md row 239). Returns the number of rows
    retired and ``{asset id: object key}`` for ``delete_retired_objects``,
    which the caller runs once that transaction has committed. An object any
    other row names, deleted or not, is not listed: it stays in storage.
    """
    embedded = set(extract_asset_ids(embedded_html or "", "image-component"))
    ids = [asset_id for asset_id in new_asset_ids if normalise_asset_id(str(asset_id)) not in embedded]
    assets = list(FileAsset.objects.filter(id__in=ids, is_deleted=False))
    if not assets:
        return 0, {}
    now = timezone.now()
    for asset in assets:
        asset.is_deleted = True
        asset.deleted_at = now
        asset.storage_metadata = {**(asset.storage_metadata or {}), RETIRED_MARKER: "description-copy"}
        asset.save(update_fields=["is_deleted", "deleted_at", "storage_metadata"], disable_auto_set_user=True)
    objects = {
        str(asset.id): asset.asset.name
        for asset in assets
        if asset.asset.name and not FileAsset.all_objects.filter(asset=asset.asset.name).exclude(id=asset.id).exists()
    }
    return len(assets), objects


def delete_retired_objects(objects):
    """Delete the stored objects of retired copies (``{asset id: key}``).

    Each was stored by the copy task for its row alone. A failed delete is
    logged with the ids and keys and leaves the row retired.
    """
    if objects and not S3Storage().delete_files(list(objects.values())):
        log.warning(
            "description-copy:retire-storage-failed assets %s left in storage as %s",
            ", ".join(objects),
            ", ".join(objects.values()),
        )


def rewrite_description(model_class, entity_identifier, outcome, duplicated_assets, tag="image-component"):
    """Write the copy's result into the entity's current description.

    Fork (FORK.md row 239). Runs in one transaction that holds the entity row
    (``FOR NO KEY UPDATE``) and reads ``description_html`` again there, so an
    edit made while the copies were stored is neither overwritten nor left
    pointing at a copy being retired. Against that description, every copy
    this task made or reuses (``duplicated_assets``, ``outcome.stale``):

    - whose source it embeds replaces the source;
    - whose own id it embeds stays as it is;
    - that it embeds in neither form is retired.

    Images removed by ``outcome`` (truncated, dropped) are taken out; images
    added meanwhile keep their ``src``. The row is saved without
    ``BaseModel``'s current-user stamping (a worker has no user), so
    ``created_by`` and ``updated_by`` stay as the request set them.

    The stored objects of retired copies are deleted once the transaction
    commits (``transaction.on_commit``), never while the row is held and
    never when it rolls back.

    Returns the new description, the ``updated_at`` this save wrote and the
    number of copies retired.
    """
    with transaction.atomic():
        entity = model_class.objects.select_for_update(no_key=True).get(id=entity_identifier)
        current_html = entity.description_html or ""
        embedded = set(extract_asset_ids(current_html, tag))
        replacements = []
        unreferenced = []
        for entry in [*duplicated_assets, *outcome.stale]:
            if normalise_asset_id(str(entry["old_asset_id"])) in embedded:
                replacements.append(entry)
            elif normalise_asset_id(str(entry["new_asset_id"])) not in embedded:
                unreferenced.append(entry["new_asset_id"])
        retired, objects = retire_copies(unreferenced, embedded_html=current_html) if unreferenced else (0, {})
        removed = set(outcome.truncated) | set(outcome.dropped)
        if removed:
            current_html = drop_images(current_html, removed, tag)
        entity.description_html = replace_asset_ids(current_html, tag, replacements)
        entity.save(disable_auto_set_user=True)
        if objects:
            transaction.on_commit(lambda: delete_retired_objects(objects))
    return entity.description_html, entity.updated_at, retired


def store_converted_description(model_class, entity_identifier, converted_html, converted_at, external_data):
    """Save the live server's conversion of ``converted_html``, if still current.

    Fork (FORK.md row 239). The conversion is requested after the rewrite has
    committed, so the description may have been edited meanwhile. The row is
    locked again (``FOR NO KEY UPDATE``) and ``description_json`` and
    ``description_binary`` are written only while ``description_html`` is
    still the HTML that was converted and ``updated_at`` is still
    ``converted_at``, the value the rewrite's save wrote. Any save since then,
    including an edit that was reverted to the same HTML, keeps its own binary
    and JSON. Returns whether the conversion was saved.
    """
    with transaction.atomic():
        entity = model_class.objects.select_for_update(no_key=True).get(id=entity_identifier)
        if entity.description_html != converted_html or entity.updated_at != converted_at:
            log.info("description-copy:conversion-superseded %s kept the newer description", entity_identifier)
            return False
        entity.description_json = external_data.get("description_json")
        entity.description_binary = base64.b64decode(external_data.get("description_binary"))
        entity.save(
            update_fields=["description_json", "description_binary", "updated_at"],
            disable_auto_set_user=True,
        )
    return True


def drop_images(html, asset_ids, tag="image-component"):
    """Remove the elements of assets that were not copied.

    Same rule as the work item copy (``plane.ext.services.issue_description_copy``):
    an element left pointing at the source's asset is not this copy's file, and
    a missing image is clearer than one that silently shares another record's.
    """
    if not asset_ids:
        return html
    asset_ids = {normalise_asset_id(str(asset_id)) for asset_id in asset_ids} - {None}
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.find_all(tag):
        if normalise_asset_id(element.get("src")) in asset_ids:
            element.decompose()
    return str(soup)


# Marks a task queued without ``max_copies``: only a web pod of a release
# before this bound queues one (hangar-v0.8.0 and earlier; the first tagged
# release carrying a ``max_copies``-aware task is the one after 0.8.0).
_NOT_GIVEN = object()


def _resolve_max_copies(max_copies, entity_name, entity_identifier):
    """The bound to copy with; None only for a task queued by an older release.

    Fails closed: anything that is not a non-negative integer copies nothing.
    """
    if max_copies is _NOT_GIVEN:
        # TODO(next release): remove this compatibility path and the default,
        # making ``max_copies`` a required keyword. It exists only for tasks
        # queued by a web pod of the previous release before the upgrade.
        log.warning(
            "%s:copy-unbounded-deprecated %s queued without max_copies; copying every image. "
            "Callers must pass max_copies; this path is removed in the next release.",
            str(entity_name).lower(),
            entity_identifier,
        )
        return None
    if isinstance(max_copies, bool) or not isinstance(max_copies, int) or max_copies < 0:
        log.error(
            "%s:copy-bound-invalid %s max_copies=%r; copying no image",
            str(entity_name).lower(),
            entity_identifier,
            max_copies,
        )
        return 0
    return max_copies


# Storage errors are retried this many times, after 10, 20 and 40 seconds,
# before the images they hit keep pointing at the source.
COPY_STORAGE_RETRIES = 3


@shared_task(bind=True, max_retries=COPY_STORAGE_RETRIES)
def copy_s3_objects_of_description_and_assets(
    self, entity_name, entity_identifier, project_id, slug, user_id, *, max_copies=_NOT_GIVEN, copied=None
):
    """
    Step 1: Extract asset ids from the description_html of the entity
    Step 2: Duplicate the assets
    Step 3: Update the description_html of the entity with the new asset ids (change the src of img tag)
    Step 4: Request the live server to generate the description_binary and description for the entity

    ``max_copies`` (keyword only) is the number of files the request was
    charged for; the copy stores no more (FORK.md rows 218 and 222).
    ``copied`` is set only by the task's own retry: the copies an earlier
    attempt made, reused rather than copied again.

    Returns counts of the images copied, removed (``dropped``: unreadable or
    invalid; ``truncated``: over the bound) and left pointing at the source
    (``kept``), also logged as ``<entity>:assets-copied``. The page duplicate
    has no notice channel to the user, so this is where the count surfaces.
    """
    try:
        bound = _resolve_max_copies(max_copies, entity_name, entity_identifier)
        model_class = {"PAGE": Page, "ISSUE": Issue}.get(entity_name)
        if not model_class:
            raise ValueError(f"Unsupported entity_name: {entity_name}")

        entity = model_class.objects.get(id=entity_identifier)
        asset_ids = extract_asset_ids(entity.description_html, "image-component")

        outcome = CopyOutcome()
        duplicated_assets = copy_assets(
            entity,
            entity_identifier,
            project_id,
            asset_ids,
            user_id,
            max_copies=bound,
            outcome=outcome,
            task_id=self.request.id,
            already_copied={
                entry.get("old_asset_id"): entry.get("new_asset_id")
                for entry in (copied or [])
                if isinstance(entry, dict)
            },
        )
        if outcome.failed and self.request.retries < self.max_retries:
            # Nothing is written yet: the retry re-reads the description and
            # reuses these copies, so it neither copies twice nor exceeds the
            # bound, which counts copies that succeeded.
            retry_kwargs = {"copied": outcome.copies}
            if max_copies is not _NOT_GIVEN:
                retry_kwargs["max_copies"] = bound
            raise self.retry(
                args=[entity_name, str(entity_identifier), str(project_id), slug, str(user_id)],
                kwargs=retry_kwargs,
                countdown=10 * 2**self.request.retries,
            )

        if outcome.truncated:
            # The description gained images after the request was charged.
            # Mirrors `work_items:assets-truncated` in the work item copy.
            log.warning(
                "%s:assets-truncated %s copied %d, left %d uncopied",
                entity_name.lower(),
                entity_identifier,
                len(duplicated_assets),
                len(outcome.truncated),
            )
        # Last attempt: written into the description as it is now, in one
        # transaction; copies nothing references any more are retired.
        removed = set(outcome.truncated) | set(outcome.dropped)
        updated_html, updated_at, retired = rewrite_description(
            model_class, entity_identifier, outcome, duplicated_assets
        )

        result = {
            "copied": len(duplicated_assets),
            "dropped": len(outcome.dropped),
            "truncated": len(outcome.truncated),
            "kept": len(set(asset_ids)) - len(duplicated_assets) - len(removed),
            "failed": len(outcome.failed),
            "retired": retired,
        }
        log.info(
            "%s:assets-copied %s copied %d, dropped %d, truncated %d, kept %d (storage errors %d)",
            entity_name.lower(),
            entity_identifier,
            result["copied"],
            result["dropped"],
            result["truncated"],
            result["kept"],
            result["failed"],
        )
        if outcome.dropped or outcome.failed:
            log.warning(
                "%s:assets-dropped %s dropped %d, kept %d at the source after storage errors",
                entity_name.lower(),
                entity_identifier,
                len(outcome.dropped),
                len(outcome.failed),
            )

        external_data = sync_with_external_service(entity_name, updated_html)

        if external_data:
            store_converted_description(model_class, entity_identifier, updated_html, updated_at, external_data)

        return result
    except Retry:
        raise
    except Exception as e:
        log_exception(e)
        return []
