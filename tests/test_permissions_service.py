from datetime import date

import pytest

from app import models
from app.services.credential_security import hash_secret
from app.services.permissions import (
    SRS_ROLE_PERMISSIONS,
    AuthorizationError,
    has_permission,
    require_permission,
)


def test_permission_matrix_matches_seeded_srs_roles(stage5_session):
    for role_name, expected_codes in SRS_ROLE_PERMISSIONS.items():
        role = stage5_session.query(models.Role).filter_by(name=role_name).one()
        user = models.User(
            user_code=f"{role_name[:3].upper()}001",
            name=role_name,
            password_hash=hash_secret("Permission Test Password 123!"),
            role=role,
            joining_date=date(2026, 11, 29),
            must_change_password=False,
        )
        stage5_session.add(user)
        stage5_session.flush()

        actual_codes = {
            permission.permission_code for permission in role.permissions
        }
        assert actual_codes == set(expected_codes)
        for code in set().union(*SRS_ROLE_PERMISSIONS.values()):
            assert has_permission(user, code) is (code in expected_codes)


def test_require_permission_decorator_enforces_service_access(stage5_session):
    owner = stage5_session.query(models.Role).filter_by(name="Owner").one()
    cashier = stage5_session.query(models.Role).filter_by(name="Cashier").one()
    owner_user = models.User(
        user_code="OWN001",
        name="Owner",
        password_hash=hash_secret("Owner Test Password 123!"),
        role=owner,
        joining_date=date(2026, 11, 29),
        must_change_password=False,
    )
    cashier_user = models.User(
        user_code="CASH001",
        name="Cashier",
        password_hash=hash_secret("Cashier Test Password 123!"),
        role=cashier,
        joining_date=date(2026, 11, 29),
        must_change_password=False,
    )

    @require_permission("users.manage")
    def manage_users(*, actor):
        return actor.user_code

    stage5_session.add_all([owner_user, cashier_user])
    stage5_session.flush()
    assert manage_users(actor=owner_user) == "OWN001"
    with pytest.raises(AuthorizationError):
        manage_users(actor=cashier_user)


def test_inactive_or_password_change_required_user_has_no_permissions(stage5_session):
    role = stage5_session.query(models.Role).filter_by(name="Owner").one()
    user = models.User(
        user_code="OWN001",
        name="Owner",
        password_hash=hash_secret("Owner Test Password 123!"),
        role=role,
        joining_date=date(2026, 11, 29),
        must_change_password=True,
    )
    stage5_session.add(user)
    stage5_session.flush()

    assert not has_permission(user, "users.manage")
    user.must_change_password = False
    user.is_active = False
    assert not has_permission(user, "users.manage")
