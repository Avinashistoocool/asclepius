#!/usr/bin/env python3
"""Install (or remove) the rule-compliance pre-commit hook.

    python scripts/install_hooks.py              # install
    python scripts/install_hooks.py --uninstall  # remove, restoring any backed-up hook

The hook lives in the repository's common hooks directory, so it is shared by every
worktree. On each commit it runs ``python scripts/rulecheck.py --staged`` from the
worktree being committed; FAILs in staged files block the commit and RISKs only warn.
A worktree whose branch does not contain scripts/rulecheck.py is skipped with a note.
Bypass once (not recommended) with ``git commit --no-verify``.
"""
from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys

MARKER = "# asclepius-rulecheck-hook"
HOOK = f"""#!/bin/sh
{MARKER}
# Installed by scripts/install_hooks.py: NIDAR rule-compliance gate.
root="$(git rev-parse --show-toplevel)" || exit 0
if [ ! -f "$root/scripts/rulecheck.py" ]; then
  echo "rulecheck: scripts/rulecheck.py not on this branch; skipping rule check." >&2
  exit 0
fi
for py in python3 python py; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys; sys.exit(sys.version_info < (3, 8))" 2>/dev/null; then
    exec "$py" "$root/scripts/rulecheck.py" --staged -q
  fi
done
echo "rulecheck: no Python 3.8+ found; skipping rule check." >&2
exit 0
"""


def hooks_dir() -> str:
    out = subprocess.run(["git", "rev-parse", "--git-common-dir"], capture_output=True, text=True, check=True)
    common = os.path.abspath(out.stdout.strip())
    cfg = subprocess.run(["git", "config", "--get", "core.hooksPath"], capture_output=True, text=True)
    if cfg.returncode == 0 and cfg.stdout.strip():
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             check=True).stdout.strip()
        return os.path.abspath(os.path.join(top, os.path.expanduser(cfg.stdout.strip())))
    return os.path.join(common, "hooks")


def install(path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    msg = "installed"
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            ours = MARKER in fh.read()
        if ours:
            msg = "updated"
        else:
            os.replace(path, path + ".pre-rulecheck")
            msg = f"installed (previous hook saved as {os.path.basename(path)}.pre-rulecheck)"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(HOOK)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return msg


def uninstall(path: str) -> str:
    if not os.path.exists(path):
        return "no pre-commit hook installed"
    with open(path, encoding="utf-8", errors="replace") as fh:
        ours = MARKER in fh.read()
    if not ours:
        return "pre-commit hook is not ours; left untouched"
    os.remove(path)
    if os.path.exists(path + ".pre-rulecheck"):
        os.replace(path + ".pre-rulecheck", path)
        return "removed; previous hook restored"
    return "removed"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args(argv)
    try:
        path = os.path.join(hooks_dir(), "pre-commit")
    except subprocess.CalledProcessError:
        print("install_hooks: not inside a git repository", file=sys.stderr)
        return 2
    print(f"pre-commit hook {uninstall(path) if a.uninstall else install(path)}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
