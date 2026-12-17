import json

import pytest

from supplychain import auth, security


def test_hash_and_verify():
    h = security.hash_password("Correct#Horse9")
    assert h.startswith("pbkdf2_sha256$")
    assert "Correct#Horse9" not in h
    assert security.verify_password("Correct#Horse9", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("x", "not-a-hash")
    # same password, different salt -> different hash
    assert security.hash_password("Correct#Horse9") != h


def test_user_store(tmp_path):
    path = tmp_path / "users.json"
    security.add_user("Alice", "Supply#2024ok", "Alice M.", "logistics", path=path)
    stored = json.loads(path.read_text())
    assert "alice" in stored and "Supply#2024ok" not in path.read_text()
    assert security.authenticate("alice", "Supply#2024ok", path)["role"] == "logistics"
    assert security.authenticate("ALICE ", "Supply#2024ok", path) is not None
    assert security.authenticate("alice", "nope", path) is None
    assert security.authenticate("bob", "Supply#2024ok", path) is None
    assert security.remove_user("alice", path)
    assert security.authenticate("alice", "Supply#2024ok", path) is None


@pytest.mark.parametrize("username,password,role", [
    ("bad user", "Strong#pass1", "admin"),     # space in the name
    ("carol", "short1", "admin"),              # weak password
    ("carol", "Strong#pass1", "superuser"),    # unknown role
])
def test_user_validation(tmp_path, username, password, role):
    with pytest.raises(ValueError):
        security.add_user(username, password, "Carol", role, path=tmp_path / "u.json")


def test_throttle_locks_and_resets():
    t = security.LoginThrottle(max_failures=3, window=60, lock=120)
    assert not t.failure("dave", now=1000)
    assert not t.failure("dave", now=1001)
    assert t.failure("dave", now=1002)          # third failure locks
    assert t.locked_for("dave", now=1010) == 112
    assert t.locked_for("dave", now=1200) == 0  # lock expired
    t.failure("erin", now=1000)
    t.success("erin")
    assert t.locked_for("erin", now=1001) == 0


def test_old_failures_do_not_count():
    t = security.LoginThrottle(max_failures=3, window=60, lock=120)
    t.failure("frank", now=0)
    t.failure("frank", now=10)
    assert not t.failure("frank", now=100)      # the first two are outside the window


@pytest.mark.parametrize("value,expected", [
    ("/", "/"), ("/app?x=1", "/app?x=1"), (None, "/"), ("", "/"),
    ("//evil.example.com", "/"), ("https://evil.example.com", "/"), ("/\\evil", "/"),
])
def test_redirect_is_local_only(value, expected):
    assert auth._safe_next(value) == expected


def test_password_rules():
    assert security.password_problems("abc") != []
    assert security.password_problems("LongEnough12") == []
