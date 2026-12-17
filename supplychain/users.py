"""Manage user accounts.

    python -m supplychain.users init-demo           # create the demo accounts
    python -m supplychain.users add alice --role logistics --name "Alice M."
    python -m supplychain.users passwd alice
    python -m supplychain.users remove alice
    python -m supplychain.users list
"""

from __future__ import annotations

import argparse
import getpass
import sys

from . import security


def _ask_password() -> str:
    while True:
        pw = getpass.getpass("Password: ")
        if problems := security.password_problems(pw):
            print("The password needs " + ", ".join(problems) + ".")
            continue
        if pw != getpass.getpass("Repeat password: "):
            print("The passwords do not match.")
            continue
        return pw


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m supplychain.users", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-demo", help="create the demo accounts (admin, logistics, itops)")
    a = sub.add_parser("add", help="add or replace a user")
    a.add_argument("username")
    a.add_argument("--role", required=True, choices=list(security.ROLES))
    a.add_argument("--name", default=None)
    pw = sub.add_parser("passwd", help="change a password")
    pw.add_argument("username")
    r = sub.add_parser("remove", help="delete a user")
    r.add_argument("username")
    sub.add_parser("list", help="list users")
    args = p.parse_args(argv)

    if args.cmd == "init-demo":
        for user, (name, role, password) in security.DEMO_USERS.items():
            security.add_user(user, password, name, role)
        print("Demo accounts created: " + ", ".join(security.DEMO_USERS) +
              ". Passwords are in the README; change them before sharing the app.")
    elif args.cmd == "add":
        security.add_user(args.username, _ask_password(), args.name or args.username, args.role)
        print(f"User {args.username} saved.")
    elif args.cmd == "passwd":
        users = security.load_users()
        u = users.get(args.username.lower())
        if not u:
            print(f"No user called {args.username}.")
            return 1
        security.add_user(args.username, _ask_password(), u["name"], u["role"])
        print("Password changed.")
    elif args.cmd == "remove":
        print("User removed." if security.remove_user(args.username) else "No such user.")
    elif args.cmd == "list":
        users = security.load_users()
        if not users:
            print("No users yet. Run: python -m supplychain.users init-demo")
        for name, u in sorted(users.items()):
            print(f"{name:<15} {u['role']:<10} {u['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
