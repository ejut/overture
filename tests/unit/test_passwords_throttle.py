import pytest

from overture.security import passwords
from overture.security.passwords import WeakPasswordError, hash_password, verify_password
from overture.security.throttle import LoginThrottle


def test_hash_roundtrip_and_salting() -> None:
    a, b = hash_password("correct horse"), hash_password("correct horse")
    assert a != b and a.startswith("scrypt$")
    assert verify_password("correct horse", a) and verify_password("correct horse", b)
    assert not verify_password("wrong", a)


def test_old_hashes_keep_verifying_after_parameters_change(monkeypatch: pytest.MonkeyPatch) -> None:
    stored = hash_password("secret-pass")
    monkeypatch.setattr(passwords, "SCRYPT_N", 2**6)
    assert verify_password("secret-pass", stored)
    assert hash_password("secret-pass").split("$")[1] == str(2**6)


@pytest.mark.parametrize(
    "stored", ["", "plain", "bcrypt$1$2$3$4$5", "scrypt$x$8$1$AA==$AA==", "a$b"]
)
def test_malformed_hashes_never_verify_or_raise(stored: str) -> None:
    assert verify_password("anything", stored) is False


def test_strength_rules() -> None:
    passwords.check_strength("long enough", "bob")
    for bad, user in (("short", ""), ("x" * 300, ""), ("Bobbobbob", "bobbobbob")):
        with pytest.raises(WeakPasswordError):
            passwords.check_strength(bad, user)


def test_throttle_locks_after_repeated_failures_and_resets_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = LoginThrottle(max_failures=3, window=100)
    for _ in range(2):
        t.failure("1.2.3.4", "bob")
    assert t.retry_after("1.2.3.4", "bob") == 0
    t.failure("1.2.3.4", "bob")
    assert 0 < t.retry_after("1.2.3.4", "bob") <= 101
    assert t.retry_after("1.2.3.4", "alice") == 0 and t.retry_after("9.9.9.9", "bob") == 0
    t.success("1.2.3.4", "bob")
    assert t.retry_after("1.2.3.4", "bob") == 0


def test_throttle_window_expires_and_memory_is_bounded() -> None:
    clock = [0.0]
    import overture.security.throttle as mod

    mod.time.monotonic = lambda: clock[0]  # type: ignore[assignment]
    try:
        t = LoginThrottle(max_failures=2, window=10, max_keys=5)
        t.failure("c", "u")
        t.failure("c", "u")
        assert t.retry_after("c", "u") > 0
        clock[0] = 11
        assert t.retry_after("c", "u") == 0
        for i in range(50):
            t.failure("c", f"user{i}")
        assert len(t._failures) <= 5
    finally:
        import time

        mod.time.monotonic = time.monotonic  # type: ignore[assignment]
