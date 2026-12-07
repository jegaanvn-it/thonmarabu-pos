from __future__ import annotations

from argon2 import Type

from app.services import credential_security

_production_hasher_factory = credential_security.password_hasher.__wrapped__


def test_test_argon2_configuration_is_fast_and_separate_from_production():
    test_hasher = credential_security.password_hasher()
    production_hasher = _production_hasher_factory()

    assert (test_hasher.time_cost, test_hasher.memory_cost, test_hasher.parallelism) == (
        1,
        1024,
        1,
    )
    assert production_hasher.type is Type.ID
    assert (
        production_hasher.time_cost,
        production_hasher.memory_cost,
        production_hasher.parallelism,
    ) == (
        credential_security.PRODUCTION_ARGON2_TIME_COST,
        credential_security.PRODUCTION_ARGON2_MEMORY_COST,
        credential_security.PRODUCTION_ARGON2_PARALLELISM,
    )
    assert (
        credential_security.PRODUCTION_ARGON2_TIME_COST,
        credential_security.PRODUCTION_ARGON2_MEMORY_COST,
        credential_security.PRODUCTION_ARGON2_PARALLELISM,
    ) == (3, 65536, 4)
