#!/usr/bin/env python3
"""Check and update pinned toolchain & runtime versions (Go, Node.js, rclone).

Usage:
  python3 .github/scripts/update_deps.py [--update-go] [--update-node] [--update-rclone] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GO_MOD = ROOT / "go.mod"
DOCKERFILE = ROOT / "Dockerfile"
MAKEFILE = ROOT / "Makefile"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"


def fetch_json(url: str) -> object:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "rclone-manager-dependency-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def url_exists(url: str) -> bool:
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "rclone-manager-dependency-updater"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def parse_version(ver: str) -> tuple[int, ...]:
    return tuple(int(part) for part in ver.strip().lstrip("v").split("."))


def latest_go_minor() -> str:
    releases = fetch_json("https://go.dev/dl/?mode=json")
    best: tuple[int, int] | None = None
    for rel in releases:  # type: ignore[union-attr]
        if not rel.get("stable"):
            continue
        ver = rel.get("version", "")
        m = re.match(r"^go(\d+)\.(\d+)(?:\.\d+)?$", ver)
        if not m:
            continue
        candidate = (int(m.group(1)), int(m.group(2)))
        if best is None or candidate > best:
            best = candidate
    if best is None:
        raise RuntimeError("Could not determine latest stable Go version")
    return f"{best[0]}.{best[1]}"


def latest_node_major() -> str:
    releases = fetch_json("https://nodejs.org/dist/index.json")
    best: int | None = None
    for rel in releases:  # type: ignore[union-attr]
        if not rel.get("lts"):
            continue
        ver = rel.get("version", "")
        m = re.match(r"^v(\d+)\.", ver)
        if not m:
            continue
        major = int(m.group(1))
        if best is None or major > best:
            best = major
    if best is None:
        raise RuntimeError("Could not determine latest LTS Node.js version")
    return str(best)


def latest_rclone_version() -> str:
    release = fetch_json("https://api.github.com/repos/rclone/rclone/releases/latest")
    tag = str(release.get("tag_name", "")).lstrip("v")  # type: ignore[union-attr]
    if not re.match(r"^\d+\.\d+\.\d+$", tag):
        raise RuntimeError(f"Unexpected rclone release tag: {tag!r}")
    sha_url = f"https://downloads.rclone.org/v{tag}/SHA256SUMS"
    if not url_exists(sha_url):
        raise RuntimeError(f"rclone SHA256SUMS not available yet at {sha_url}")
    return tag


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str, dry_run: bool) -> None:
    if not dry_run:
        path.write_text(content, encoding="utf-8")


def current_go_version() -> str:
    m = re.search(r"^go\s+(\d+\.\d+)", read_text(GO_MOD), re.MULTILINE)
    if not m:
        raise RuntimeError("Could not find 'go X.Y' in go.mod")
    return m.group(1)


def current_node_version() -> str:
    m = re.search(r"node:(\d+)-alpine", read_text(DOCKERFILE))
    if not m:
        raise RuntimeError("Could not find 'node:<major>-alpine' in Dockerfile")
    return m.group(1)


def current_rclone_version() -> str:
    m = re.search(r"^ARG RCLONE_VERSION=(\d+\.\d+\.\d+)$", read_text(DOCKERFILE), re.MULTILINE)
    if not m:
        raise RuntimeError("Could not find 'ARG RCLONE_VERSION=...' in Dockerfile")
    return m.group(1)


def update_go(dry_run: bool) -> tuple[str, str | None]:
    cur = current_go_version()
    latest = latest_go_minor()
    if parse_version(latest) <= parse_version(cur):
        return cur, None

    go_mod = re.sub(
        r"^(go\s+)\d+\.\d+(\.\d+)?",
        rf"\g<1>{latest}",
        read_text(GO_MOD),
        count=1,
        flags=re.MULTILINE,
    )
    dockerfile = re.sub(
        r"golang:\d+\.\d+(?:\.\d+)?-alpine",
        f"golang:{latest}-alpine",
        read_text(DOCKERFILE),
    )
    ci_yml = re.sub(
        r'(go-version:\s*")\d+\.\d+(?:\.\d+)?(")',
        rf"\g<1>{latest}\g<2>",
        read_text(CI_YML),
    )

    write_text(GO_MOD, go_mod, dry_run)
    write_text(DOCKERFILE, dockerfile, dry_run)
    write_text(CI_YML, ci_yml, dry_run)
    return latest, f"Go: `{cur}` -> `{latest}`"


def update_node(dry_run: bool) -> tuple[str, str | None]:
    cur = current_node_version()
    latest = latest_node_major()
    if int(latest) <= int(cur):
        return cur, None

    dockerfile = re.sub(
        r"node:\d+-alpine",
        f"node:{latest}-alpine",
        read_text(DOCKERFILE),
    )
    ci_yml = re.sub(
        r'(node-version:\s*")\d+(")',
        rf"\g<1>{latest}\g<2>",
        read_text(CI_YML),
    )

    write_text(DOCKERFILE, dockerfile, dry_run)
    write_text(CI_YML, ci_yml, dry_run)
    return latest, f"Node.js: `{cur}` -> `{latest}`"


def update_rclone(dry_run: bool) -> tuple[str, str | None]:
    cur = current_rclone_version()
    latest = latest_rclone_version()
    if parse_version(latest) <= parse_version(cur):
        return cur, None

    dockerfile = re.sub(
        r"^(ARG RCLONE_VERSION=)\d+\.\d+\.\d+$",
        rf"\g<1>{latest}",
        read_text(DOCKERFILE),
        flags=re.MULTILINE,
    )
    makefile = re.sub(
        r"^(RCLONE_VERSION \?= )\d+\.\d+\.\d+$",
        rf"\g<1>{latest}",
        read_text(MAKEFILE),
        flags=re.MULTILINE,
    )
    ci_yml = read_text(CI_YML).replace(cur, latest)

    write_text(DOCKERFILE, dockerfile, dry_run)
    write_text(MAKEFILE, makefile, dry_run)
    write_text(CI_YML, ci_yml, dry_run)
    return latest, f"rclone: `{cur}` -> `{latest}`"


def set_github_output(values: dict[str, str]) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        return
    with open(out_path, "a", encoding="utf-8") as f:
        for key, val in values.items():
            if "\n" in val:
                delimiter = "EOF_UPDATE_DEPS"
                f.write(f"{key}<<{delimiter}\n{val}\n{delimiter}\n")
            else:
                f.write(f"{key}={val}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Update pinned toolchain versions.")
    parser.add_argument("--update-go", action="store_true", help="Check and update Go version")
    parser.add_argument("--update-node", action="store_true", help="Check and update Node.js version")
    parser.add_argument("--update-rclone", action="store_true", help="Check and update rclone version")
    parser.add_argument("--current-only", action="store_true", help="Only emit current versions without checking upstream")
    parser.add_argument("--dry-run", action="store_true", help="Print changes without modifying files")
    args = parser.parse_args()

    run_all = not (args.update_go or args.update_node or args.update_rclone or args.current_only)
    changes: list[str] = []

    go_ver = current_go_version()
    node_ver = current_node_version()
    rclone_ver = current_rclone_version()

    if not args.current_only:
        if args.update_go or run_all:
            go_ver, msg = update_go(args.dry_run)
            if msg:
                changes.append(msg)

        if args.update_node or run_all:
            node_ver, msg = update_node(args.dry_run)
            if msg:
                changes.append(msg)

        if args.update_rclone or run_all:
            rclone_ver, msg = update_rclone(args.dry_run)
            if msg:
                changes.append(msg)

    summary = "\n".join(f"- {c}" for c in changes) if changes else "No toolchain version updates needed."
    print(summary)
    set_github_output(
        {
            "go_version": go_ver,
            "node_version": node_ver,
            "rclone_version": rclone_ver,
            "toolchain_summary": summary,
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
