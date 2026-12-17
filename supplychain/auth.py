"""Login for `panel serve` (Bokeh/Panel auth module).

Used with:  panel serve app.py --auth-module supplychain/auth.py --cookie-secret <secret>
(`python -m supplychain.serve` does this for you.)

Every page of the dashboard requires a valid signed "user" cookie. The login page is
templates/login.html.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # this file is loaded by path, not as a package module
    sys.path.insert(0, str(ROOT))

from tornado import template  # noqa: E402
from tornado.web import RequestHandler  # noqa: E402

from supplychain import security  # noqa: E402

SESSION_DAYS = 1
COOKIE_NAME = "user"
_THROTTLE = security.LoginThrottle()
_LOADER = template.Loader(str(ROOT / "templates"))

login_url = "/login"
logout_url = "/logout"


def get_user(request_handler):
    """Return the user name of a valid session, or None (Bokeh then redirects to login_url)."""
    raw = request_handler.get_secure_cookie(COOKIE_NAME, max_age_days=SESSION_DAYS)
    if not raw:
        return None
    username = raw.decode("utf-8")
    # The account may have been removed since the cookie was issued
    return username if security.public_profile(username) else None


def _safe_next(value: str | None) -> str:
    """Only allow redirects to pages of this site."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


class LoginHandler(RequestHandler):
    def _render(self, error: str = "", info: str = "", username: str = "", status: int = 200):
        self.set_status(status)
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Frame-Options", "DENY")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Referrer-Policy", "no-referrer")
        self.write(_LOADER.load("login.html").generate(
            error=error, info=info, username=username,
            next_url=_safe_next(self.get_argument("next", "/")),
            demo=bool(security.demo_users_unchanged()),
        ))

    def get(self):
        info = "You have been signed out." if self.get_argument("logged_out", None) else ""
        if self.get_argument("expired", None):
            info = "Your session has expired. Please sign in again."
        self._render(info=info)

    def post(self):
        username = self.get_argument("username", "").strip().lower()[:64]
        password = self.get_argument("password", "")
        ip = self.request.remote_ip or ""
        if not username or not password:
            return self._render(error="Enter your user name and password.", username=username,
                                status=400)
        wait = _THROTTLE.locked_for(username)
        if wait:
            security.audit("login_blocked", username, ip, f"locked for {wait} s")
            return self._render(
                error=f"Too many failed attempts. Try again in {wait // 60 + 1} minute(s).",
                username=username, status=429)
        profile = security.authenticate(username, password)
        if not profile:
            locked = _THROTTLE.failure(username)
            security.audit("login_locked" if locked else "login_failed", username, ip)
            msg = ("Too many failed attempts. The account is locked for 15 minutes." if locked
                   else "Incorrect user name or password.")
            return self._render(error=msg, username=username, status=401)
        _THROTTLE.success(username)
        self.set_secure_cookie(COOKIE_NAME, username, expires_days=SESSION_DAYS, httponly=True,
                               samesite="Lax",
                               secure=self.request.protocol == "https")
        security.audit("login_success", username, ip)
        self.redirect(_safe_next(self.get_argument("next", "/")))


class LogoutHandler(RequestHandler):
    def get(self):
        raw = self.get_secure_cookie(COOKIE_NAME)
        if raw:
            security.audit("logout", raw.decode("utf-8"), self.request.remote_ip or "")
        self.clear_cookie(COOKIE_NAME)
        self.redirect(login_url + "?" + urlencode({"logged_out": 1}))
