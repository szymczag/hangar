# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A work item export is private and still downloads through its presigned URL.

The export file is written without a public ACL, so the presigned URL the export
records is the only way to read it: an unsigned GET is refused. This runs the real upload against the object
store on both paths `upload_to_s3` takes (MinIO and S3) and downloads the file
through the recorded URL.
"""

import io
import os
import urllib.error
import urllib.request
import uuid

import pytest
from django.test import override_settings

from plane.bgtasks.export_task import upload_to_s3
from plane.db.models import ExporterHistory, User, Workspace


@pytest.mark.storage
@pytest.mark.django_db
@pytest.mark.parametrize("use_minio", [True, False])
def test_the_export_downloads_through_its_presigned_url(object_store, use_minio):
    client, bucket, _ = object_store
    endpoint = os.environ["AWS_S3_ENDPOINT_URL"]
    tag = uuid.uuid4().hex[:8]
    owner = User.objects.create(email=f"owner-{tag}@corp.example", username=uuid.uuid4().hex)
    workspace = Workspace.objects.create(name=f"ws{tag}", slug=f"ws{tag}", owner=owner)
    exporter = ExporterHistory.objects.create(workspace=workspace, initiated_by=owner, provider="csv")
    body = b"PK export " + tag.encode()

    with override_settings(USE_MINIO=use_minio, AWS_S3_ENDPOINT_URL=endpoint, AWS_S3_PUBLIC_ENDPOINT_URL=endpoint):
        upload_to_s3(io.BytesIO(body), workspace.id, exporter.token, workspace.slug)
    exporter.refresh_from_db()
    try:
        assert exporter.status == "completed"
        with urllib.request.urlopen(exporter.url, timeout=10) as response:  # noqa: S310 - the store's own URL
            assert response.status == 200
            assert response.read() == body
        # The same object without a signature is refused.
        unsigned = f"{endpoint.rstrip('/')}/{bucket}/{exporter.key}"
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(unsigned, timeout=10)  # noqa: S310 - the store's own URL
        assert refused.value.code == 403
    finally:
        client.delete_object(Bucket=bucket, Key=exporter.key)
