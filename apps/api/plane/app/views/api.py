# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python import
from uuid import uuid4
from typing import Optional

# Third party
from rest_framework.response import Response
from rest_framework.request import Request
from rest_framework import status
from django.db import transaction

# Module import
from .base import BaseAPIView
from plane.db.models import APIToken, User, WorkspaceMember
from plane.app.serializers import APITokenSerializer, APITokenReadSerializer
from plane.license.models import InstanceAdmin

# Fork (see FORK.md): a token used to be minted by anyone signed in and reached
# every workspace its owner belonged to, so a guest in one workspace could act
# through it in another where they were an administrator. A token now names the
# workspace it is for — BaseAPIView.initial() already confines a token that does
# — and minting one requires holding a role there. The threshold lives in
# plane.utils.api_token_policy because the application reads it too, to avoid
# offering what this would refuse.
from plane.utils.api_token_policy import api_token_minimum_role


class ApiTokenEndpoint(BaseAPIView):
    def post(self, request: Request) -> Response:
        label = request.data.get("label", str(uuid4().hex))
        description = request.data.get("description", "")
        expired_at = request.data.get("expired_at", None)
        workspace_slug = (request.data.get("workspace_slug") or "").strip()

        if not workspace_slug:
            return Response(
                {"error": "Choose the workspace this token may act in."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        membership = WorkspaceMember.objects.filter(
            workspace__slug=workspace_slug,
            member=request.user,
            is_active=True,
        ).first()
        if membership is None:
            # Deliberately the same answer as an unknown slug: whether a
            # workspace exists is not something a non-member should learn here.
            return Response(
                {"error": "You are not a member of that workspace."},
                status=status.HTTP_403_FORBIDDEN,
            )

        minimum_role = api_token_minimum_role()
        if membership.role < minimum_role:
            return Response(
                {"error": "Your role in this workspace does not allow creating API tokens."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Check the user type
        user_type = 1 if request.user.is_bot else 0

        with transaction.atomic():
            # Holds the account's row, as the first proof of its mailbox does
            # (authentication.utils.account_claim.prove_mailbox). A proof that
            # committed after this request was authenticated ended the session
            # it came with and every token, so nothing is minted for it. Instance
            # administrators are exempt from that cleanup, and so from this.
            account = User.objects.select_for_update().only("id", "is_email_verified").get(pk=request.user.pk)
            if (
                account.is_email_verified
                and not request.user.is_email_verified
                and not InstanceAdmin.objects.filter(user_id=account.pk).exists()
            ):
                return Response(
                    {"error": "Your session has ended. Sign in again."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            api_token = APIToken.objects.create(
                label=label,
                description=description,
                user=request.user,
                user_type=user_type,
                expired_at=expired_at,
                workspace_id=membership.workspace_id,
            )

        serializer = APITokenSerializer(api_token)
        # Token will be only visible while creating
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def get(self, request: Request, pk: Optional[str] = None) -> Response:
        if pk is None:
            api_tokens = APIToken.objects.filter(user=request.user)
            serializer = APITokenReadSerializer(api_tokens, many=True)
            return Response(serializer.data, status=status.HTTP_200_OK)
        else:
            api_tokens = APIToken.objects.get(user=request.user, pk=pk)
            serializer = APITokenReadSerializer(api_tokens)
            return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request: Request, pk: str) -> Response:
        api_token = APIToken.objects.get(user=request.user, pk=pk)
        api_token.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def patch(self, request: Request, pk: str) -> Response:
        api_token = APIToken.objects.get(user=request.user, pk=pk)
        serializer = APITokenSerializer(api_token, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            # Answered with the read serializer, which excludes `token`. Writing
            # through APITokenSerializer is right — its read_only_fields protect
            # the secret and the ownership fields from being set — but echoing
            # its output would hand the secret back on every rename. Creation is
            # the one moment the token is legitimately shown.
            return Response(APITokenReadSerializer(api_token).data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
