# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from dataclasses import dataclass, field
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES, AuthenticationException
from plane.authentication.utils.account_claim import prove_mailbox
from plane.authentication.utils.account_state import is_deactivated
from plane.db.models import Account, FederatedIdentity, Profile, User
from plane.db.models.federated_identity import federated_binding_key


@dataclass(frozen=True)
class ExternalIdentity:
    provider: str
    issuer: str
    subject: str
    subject_format: str
    email: str
    email_verified: bool
    first_name: str = ""
    last_name: str = ""
    avatar_url: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    legacy_provider_account_id: str = ""

    def __post_init__(self):
        # Profile values a provider leaves out arrive as None; the user columns
        # they are written to are NOT NULL, so they are stored as "".
        for name in ("first_name", "last_name", "avatar_url"):
            if getattr(self, name) is None:
                object.__setattr__(self, name, "")


@dataclass(frozen=True)
class FederatedAuthenticationResult:
    user: User
    identity: FederatedIdentity
    is_signup: bool


def _auth_error(code: str, _email: str) -> AuthenticationException:
    return AuthenticationException(
        error_code=AUTHENTICATION_ERROR_CODES[code],
        error_message=code,
        payload={},
    )


def _assert_identity_matches(stored: FederatedIdentity, presented: ExternalIdentity, email: str) -> None:
    if (
        stored.provider != presented.provider
        or stored.issuer != presented.issuer
        or stored.subject_format != presented.subject_format
        or stored.subject != presented.subject
    ):
        raise _auth_error("FEDERATED_IDENTITY_CONFLICT", email)


def _create_user(adapter, external: ExternalIdentity, email: str) -> User:
    user = User(
        email=email,
        username=adapter.new_username(),
        first_name=external.first_name,
        last_name=external.last_name,
        is_password_autoset=True,
        is_email_verified=True,
    )
    user.set_unusable_password()
    user.save()
    Profile.objects.create(user=user)
    return user


def _create_identity(external: ExternalIdentity, user: User, email: str) -> FederatedIdentity:
    return FederatedIdentity.objects.create(
        user=user,
        provider=external.provider,
        issuer=external.issuer,
        subject_format=external.subject_format,
        subject=external.subject,
        email_at_link=email,
        last_email=email,
        last_authenticated_at=timezone.now(),
        metadata=external.metadata,
    )


def authenticate_external_identity(adapter) -> FederatedAuthenticationResult:
    external = adapter.external_identity
    if external is None or not external.provider or not external.issuer or not external.subject:
        raise _auth_error("FEDERATED_IDENTITY_INVALID", "")
    if external.email_verified is not True:
        raise _auth_error("FEDERATED_IDENTITY_INVALID", external.email)

    email = adapter.sanitize_email(external.email)
    binding_key = federated_binding_key(
        external.provider,
        external.issuer,
        external.subject_format,
        external.subject,
    )
    sync_existing = adapter.check_sync_enabled()

    try:
        with transaction.atomic():
            identity = (
                FederatedIdentity.objects.select_for_update()
                .select_related("user")
                .filter(binding_key=binding_key)
                .first()
            )
            signup_invite = None
            is_signup = False

            if identity is not None:
                _assert_identity_matches(identity, external, email)
                user = User.objects.select_for_update().get(pk=identity.user_id)
            else:
                legacy_account = None
                if external.legacy_provider_account_id:
                    legacy_account = (
                        Account.objects.select_for_update()
                        .select_related("user")
                        .filter(
                            provider=external.provider,
                            provider_account_id=external.legacy_provider_account_id,
                        )
                        .first()
                    )

                if legacy_account is not None:
                    user = User.objects.select_for_update().get(pk=legacy_account.user_id)
                    identity = _create_identity(external, user, email)
                    if legacy_account.identity_id not in (None, identity.id):
                        raise _auth_error("FEDERATED_IDENTITY_CONFLICT", email)
                    legacy_account.identity = identity
                    legacy_account.save(update_fields=["identity"])
                else:
                    existing_user = User.objects.select_for_update().filter(email=email).first()
                    if existing_user is not None:
                        # Fork (see FORK.md): an address is not proof of
                        # anything, so linking by one stays refused unless an
                        # administrator authorised this exact address for this
                        # issuer and the domain is pinned to this provider.
                        # claim_authorization checks all of that and records
                        # what it allowed.
                        from plane.ext.services.federated_link import claim_authorization

                        authorized = claim_authorization(
                            email=email,
                            provider=external.provider,
                            issuer=external.issuer,
                            subject=external.subject,
                            user=existing_user,
                        )
                        if authorized is None:
                            raise _auth_error("SSO_ACCOUNT_LINK_REQUIRED", email)
                        # Not a signup: the account already existed and keeps
                        # its id, memberships and history. Everything after
                        # this block — the deactivated and bot checks, the
                        # callback, the identity bookkeeping — applies exactly
                        # as it does to any other sign-in.
                        user = existing_user
                        identity = _create_identity(external, user, email)
                    else:
                        signup_invite = adapter._check_signup(email)
                        user = _create_user(adapter, external, email)
                        identity = _create_identity(external, user, email)
                        is_signup = True

                # A concurrent transaction can win the unique binding race.
                # The outer IntegrityError handler fails closed and rolls back
                # every user/invitation/account side effect from this attempt.

            if is_deactivated(user):
                raise _auth_error("USER_ACCOUNT_DEACTIVATED", email)
            if user.is_bot:
                raise _auth_error("BOT_USER_LOGIN_FORBIDDEN", email)

            if not user.is_email_verified and user.email.casefold() == email.casefold():
                # The provider vouched for this address (email_verified is
                # required above), so it proves the account's email before the
                # callback applies the invitations addressed to it, and ends the
                # access that came before the proof.
                prove_mailbox(user, rotate_password=True)

            adapter.save_user_data(user)

            if adapter.token_data:
                adapter.create_update_account(user=user, identity=identity)

            if adapter.callback:
                adapter.callback(user, is_signup, adapter.request)

            if signup_invite is not None:
                signup_invite.signup_authorized_at = timezone.now()
                signup_invite.save(update_fields=["signup_authorized_at", "updated_at"])

            identity.last_email = email
            identity.last_authenticated_at = timezone.now()
            identity.metadata = {**identity.metadata, **external.metadata}
            identity.save(update_fields=["last_email", "last_authenticated_at", "metadata", "updated_at"])
    except IntegrityError as exc:
        adapter.logger.warning(
            "Federated identity persistence conflict",
            extra={"provider": external.provider, "binding_key": binding_key},
        )
        raise _auth_error("FEDERATED_IDENTITY_CONFLICT", email) from exc

    # Profile synchronization and remote avatar I/O are deliberately outside
    # the identity transaction. Their failure must not alter account binding.
    if sync_existing and not is_signup:
        adapter.sync_user_data(user)
        if external.avatar_url:
            adapter.queue_avatar_download(external.avatar_url, user)
    elif is_signup and external.avatar_url:
        user.avatar = external.avatar_url
        user.save(update_fields=["avatar", "updated_at"])
        adapter.queue_avatar_download(external.avatar_url, user)

    return FederatedAuthenticationResult(user=user, identity=identity, is_signup=is_signup)
