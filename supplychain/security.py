"""User accounts, password hashing, login throttling and audit log.

- Passwords are never stored: only a salted PBKDF2-SHA256 hash (310,000 iterations).
- After 5 failed attempts in 15 minutes, an account is locked for 15 minutes.
- Every login, failure, lock-out and logout is written to data/audit_log.jsonl.
- The cookie secret comes from SUPPLY_COOKIE_SECRET, or is generated once and kept in
  .secrets/cookie_secret (never commit that folder).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import CONFIG_DIR, DATA_DIR, ROOT

USERS_FILE = Path(os.environ.get("SUPPLY_USERS_FILE", CONFIG_DIR / "users.json"))
AUDIT_FILE = DATA_DIR / "audit_log.jsonl"
SECRET_FILE = ROOT / ".secrets" / "cookie_secret"

ROLES = {
    "admin": "Administrator",
    "logistics": "Supply & logistics",
    "it": "IT & communications",
    "viewer": "Read only",
}
ITERATIONS = 310_000
MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
LOCK_SECONDS = 15 * 60
MIN_PASSWORD_LENGTH = 10

# Demo accounts created by `python -m supplychain.users init-demo`. Change them before
# putting the application on a network.
DEMO_USERS = {
    "admin": ("Administrator", "admin", "Admin#2023!"),
    "logistics": ("Supply officer", "logistics", "Supply#2023!"),
    "itops": ("IT officer", "it", "Network#2023!"),
}


# ------------------------------------------------------------------ passwords

def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"pbkdf2_sha256${iterations}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt),
                                     int(iterations))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# A hash used when the user does not exist, so that checking takes the same time
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def password_problems(password: str) -> list[str]:
    problems = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    if not any(c.isdigit() for c in password):
        problems.append("a digit")
    if not any(c.isalpha() for c in password):
        problems.append("a letter")
    return problems


# ------------------------------------------------------------------ user store

_lock = threading.Lock()


def load_users(path: Path = USERS_FILE) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_users(users: dict, path: Path = USERS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(users, f, indent=2, sort_keys=True)
    tmp.replace(path)


def add_user(username: str, password: str, name: str, role: str, path: Path = USERS_FILE,
             check_strength: bool = True) -> None:
    username = username.strip().lower()
    if not username.replace(".", "").replace("_", "").replace("-", "").isalnum():
        raise ValueError("Use only letters, digits, '.', '_' or '-' in user names")
    if role not in ROLES:
        raise ValueError(f"Role must be one of: {', '.join(ROLES)}")
    if check_strength and (problems := password_problems(password)):
        raise ValueError("The password needs " + ", ".join(problems))
    with _lock:
        users = load_users(path)
        users[username] = {"name": name, "role": role, "password": hash_password(password),
                           "created": now_iso()}
        save_users(users, path)


def remove_user(username: str, path: Path = USERS_FILE) -> bool:
    with _lock:
        users = load_users(path)
        found = users.pop(username.strip().lower(), None) is not None
        save_users(users, path)
    return found


def public_profile(username: str, path: Path = USERS_FILE) -> dict | None:
    u = load_users(path).get(username)
    if not u:
        return None
    return {"username": username, "name": u.get("name", username), "role": u.get("role", "viewer"),
            "role_label": ROLES.get(u.get("role", "viewer"), u.get("role", ""))}


# ------------------------------------------------------------------ throttling

class LoginThrottle:
    """Counts failed logins per user name; locks the account after too many."""

    def __init__(self, max_failures=MAX_FAILURES, window=WINDOW_SECONDS, lock=LOCK_SECONDS):
        self.max_failures, self.window, self.lock_seconds = max_failures, window, lock
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._mutex = threading.Lock()

    def locked_for(self, key: str, now: float | None = None) -> int:
        now = now or time.time()
        until = self._locked_until.get(key, 0)
        return max(0, int(until - now))

    def failure(self, key: str, now: float | None = None) -> bool:
        """Record a failure; returns True if the account is now locked."""
        now = now or time.time()
        with self._mutex:
            recent = [t for t in self._failures.get(key, []) if now - t < self.window] + [now]
            self._failures[key] = recent
            if len(recent) >= self.max_failures:
                self._locked_until[key] = now + self.lock_seconds
                self._failures[key] = []
                return True
        return False

    def success(self, key: str) -> None:
        with self._mutex:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)


def authenticate(username: str, password: str, path: Path = USERS_FILE) -> dict | None:
    users = load_users(path)
    user = users.get(username.strip().lower())
    ok = verify_password(password, user["password"] if user else _DUMMY_HASH)
    return public_profile(username.strip().lower(), path) if (user and ok) else None


# ------------------------------------------------------------------ audit & secrets

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def audit(event: str, username: str, ip: str = "", detail: str = "") -> None:
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"time": now_iso(), "event": event, "user": username[:64], "ip": ip,
                       "detail": detail})
    with _lock, open(AUDIT_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_audit(limit: int = 500) -> list[dict]:
    if not AUDIT_FILE.exists():
        return []
    with open(AUDIT_FILE, encoding="utf-8") as f:
        lines = f.readlines()[-limit:]
    return [json.loads(x) for x in reversed(lines) if x.strip()]


def cookie_secret() -> str:
    env = os.environ.get("SUPPLY_COOKIE_SECRET")
    if env:
        return env
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding="utf-8").strip()
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(48)
    SECRET_FILE.write_text(value, encoding="utf-8")
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return value


def demo_users_unchanged(path: Path = USERS_FILE) -> list[str]:
    users = load_users(path)
    return [u for u, (_, _, pw) in DEMO_USERS.items()
            if u in users and verify_password(pw, users[u]["password"])]
