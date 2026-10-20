"""
Sync the canonical playbooks (outer_loop/playbooks/*/SKILL.md, kept in git) to
where Claude Desktop reads scheduled-task prompts: ~/.claude/scheduled-tasks/
<name>/SKILL.md (plan: "Desktop stores each task's prompt there, so sync from
the repo").

    python -m outer_loop.scripts.sync_playbooks --render          # regenerate alert_catalogue.md from the JSON
    python -m outer_loop.scripts.sync_playbooks --check           # exit 1 if the target has drifted
    python -m outer_loop.scripts.sync_playbooks --apply           # copy repo -> target (only these 5 dirs)
    python -m outer_loop.scripts.sync_playbooks --target DIR ...  # default ~/.claude/scheduled-tasks

Safety: it only ever writes the five playbook directories it owns, never
deletes, never touches a task directory it does not own, and refuses to run
when the target is not a directory. Whether Desktop re-reads the file on the
next run (or caches the prompt) is NOT verified here -- press "Run now" once
after syncing, as the plan says.
"""
from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

from .. import manager_plan

PLAYBOOK_DIR = Path(__file__).resolve().parent.parent / "playbooks"
OWNED = ("operate-outer-loop", "morning-review", "triage-escalation", "dream", "calibrate")
CATALOGUE_MD = PLAYBOOK_DIR / "operate-outer-loop" / "alert_catalogue.md"


def render() -> bool:
    """Write alert_catalogue.md from alert_catalogue.json; True if it changed."""
    text = manager_plan.render_catalogue_md(manager_plan.load_catalogue())
    old = CATALOGUE_MD.read_text() if CATALOGUE_MD.is_file() else None
    if old != text:
        CATALOGUE_MD.write_text(text)
    return old != text


def files_for(name: str) -> list[Path]:
    d = PLAYBOOK_DIR / name
    return sorted(p for p in d.rglob("*") if p.is_file())


def diff(target: Path) -> list[str]:
    drift = []
    for name in OWNED:
        for src in files_for(name):
            rel = src.relative_to(PLAYBOOK_DIR / name)
            dst = target / name / rel
            if not dst.is_file():
                drift.append(f"missing  {name}/{rel}")
            elif not filecmp.cmp(src, dst, shallow=False):
                drift.append(f"differs  {name}/{rel}")
    return drift


def apply(target: Path) -> list[str]:
    done = []
    for name in OWNED:
        for src in files_for(name):
            rel = src.relative_to(PLAYBOOK_DIR / name)
            dst = target / name / rel
            if dst.is_file() and filecmp.cmp(src, dst, shallow=False):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            done.append(f"{name}/{rel}")
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", type=Path, default=Path.home() / ".claude" / "scheduled-tasks")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--render", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if a.render:
        print("alert_catalogue.md regenerated" if render() else "alert_catalogue.md already current")
        return 0
    if render():
        print("note: alert_catalogue.md was stale and has been regenerated")
    if not a.target.is_dir():
        print(f"target {a.target} is not a directory -- nothing to sync", file=sys.stderr)
        return 2
    if a.check:
        d = diff(a.target)
        print("\n".join(d) if d else "playbooks in sync")
        return 1 if d else 0
    done = apply(a.target)
    print("\n".join(f"wrote {x}" for x in done) if done else "already in sync")
    return 0


if __name__ == "__main__":
    sys.exit(main())
