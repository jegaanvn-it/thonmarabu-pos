from __future__ import annotations

import pytest
from argon2 import PasswordHasher, Type
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app import models
from app.database.base import Base
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.services.permissions import SRS_ROLE_PERMISSIONS


@pytest.fixture(autouse=True)
def _fast_argon2_for_tests(monkeypatch):
    from app.services import credential_security

    test_hasher = PasswordHasher(
        type=Type.ID,
        time_cost=1,
        memory_cost=1024,
        parallelism=1,
    )
    monkeypatch.setattr(credential_security, "password_hasher", lambda: test_hasher)


@pytest.fixture
def stage5_session(tmp_path):
    database_path = tmp_path / "stage5-test.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        poolclass=NullPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        roles = {name: models.Role(name=name) for name in SRS_ROLE_PERMISSIONS}
        session.add_all(roles.values())
        session.flush()
        for role_name, codes in SRS_ROLE_PERMISSIONS.items():
            session.add_all(
                models.RolePermission(role=roles[role_name], permission_code=code)
                for code in sorted(codes)
            )
        session.commit()
        yield session

    engine.dispose()
