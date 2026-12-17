"""Start the dashboard with login.

    python -m supplychain.serve                 # http://localhost:5006
    python -m supplychain.serve --port 8080 --no-show
    python -m supplychain.serve --address 0.0.0.0 --allow-websocket-origin myserver:5006
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from . import security
from .config import DB_PATH, ROOT
from .pipeline import run


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Start the Supply Chain Monitor")
    p.add_argument("--port", type=int, default=5006)
    p.add_argument("--address", default="localhost")
    p.add_argument("--allow-websocket-origin", action="append", default=[])
    p.add_argument("--no-show", action="store_true", help="do not open the browser")
    p.add_argument("--refresh-data", action="store_true", help="run the pipeline again first")
    args = p.parse_args(argv)

    if not security.load_users():
        print("No user accounts yet: creating the demo accounts (see README).")
        for user, (name, role, password) in security.DEMO_USERS.items():
            security.add_user(user, password, name, role)
    if demo := security.demo_users_unchanged():
        print(f"WARNING: demo accounts with their default passwords are active ({', '.join(demo)}).")
        print("         Change them with: python -m supplychain.users passwd <user>")
        if args.address not in ("localhost", "127.0.0.1"):
            print("ERROR: refusing to listen on a network address while demo passwords are active.")
            return 1
    if args.refresh_data or not DB_PATH.exists():
        run()

    cmd = [sys.executable, "-m", "panel", "serve", str(ROOT / "app.py"),
           "--auth-module", str(ROOT / "supplychain" / "auth.py"),
           "--cookie-secret", security.cookie_secret(),
           "--port", str(args.port), "--address", args.address,
           "--static-dirs", f"assets={ROOT / 'assets'}",
           "--index", "app", "--num-procs", "1"]
    origins = args.allow_websocket_origin or [f"localhost:{args.port}", f"127.0.0.1:{args.port}"]
    for o in origins:
        cmd += ["--allow-websocket-origin", o]
    if not args.no_show:
        cmd.append("--show")
    print(f"Supply Chain Monitor: http://{args.address}:{args.port}")
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
