#!/usr/bin/env python3
"""Check and update pinned toolchain & runtime versions (Go, Node.js, rclone).

Usage:
  python3 .github/scripts/update_deps.py [--update-go] [--update-node] [--update-rclone] [--update-golangci-lint] [--dry-run]
  python3 .github/scripts/update_deps.py --current-only
  python3 .github/scripts/update_deps.py --summarize-diff
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GO_MOD = ROOT / "go.mod"
DOCKERFILE = ROOT / "Dockerfile"
MAKEFILE = ROOT / "Makefile"
GOLANGCI_VERSION_FILE = ROOT / ".golangci-version"

USER_AGENT = "rclone-manager-dependency-updater"
RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}


def _build_headers(url: str, accept: str | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    if url.startswith("https://api.github.com/"):
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        headers.setdefault("Accept", "application/vnd.github+json")
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    return headers


def _retry_delay(attempt: int, err: Exception | None = None) -> float:
    if isinstance(err, urllib.error.HTTPError) and err.headers:
        retry_after = err.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            return min(float(retry_after), 30.0)
    return float(2**attempt)


def _urlopen_with_retry(
    url: str,
    *,
    method: str = "GET",
    accept: str | None = None,
    retries: int = 3,
    timeout: int = 20,
) -> tuple[int, bytes]:
    last_err: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            method=method,
            headers=_build_headers(url, accept=accept),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = b"" if method == "HEAD" else resp.read()
                return resp.status, body
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in RETRYABLE_HTTP_CODES and attempt + 1 < retries:
                time.sleep(_retry_delay(attempt, err))
                continue
            body_preview = ""
            try:
                body_preview = err.read(200).decode("utf-8", errors="replace").strip()
            except Exception:
                pass
            detail = f": {body_preview}" if body_preview else ""
            raise RuntimeError(f"HTTP {err.code} for {method} {url}{detail}") from err
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last_err = err
            if attempt + 1 < retries:
                time.sleep(_retry_delay(attempt))
                continue
            raise RuntimeError(f"Request failed for {method} {url}: {err}") from err
    raise RuntimeError(f"Request failed for {method} {url}: {last_err}")


def fetch_text(url: str, *, accept: str | None = None) -> str:
    _, body = _urlopen_with_retry(url, method="GET", accept=accept)
    return body.decode("utf-8")


def fetch_json(url: str) -> object:
    return json.loads(fetch_text(url, accept="application/json"))


def url_exists(url: str) -> bool:
    try:
        status, _ = _urlopen_with_retry(url, method="HEAD")
        return 200 <= status < 300
    except RuntimeError as err:
        if "HTTP 404 " in str(err):
            return False
        print(f"Warning: availability check failed ({err})", file=sys.stderr)
        return False


def docker_tag_exists(repo: str, tag: str) -> bool:
    return url_exists(f"https://hub.docker.com/v2/repositories/{repo}/tags/{tag}")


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
    # Prefer rclone's official version.txt to avoid GitHub API rate limits on shared runners.
    try:
        text = fetch_text("https://downloads.rclone.org/version.txt").strip()
        m = re.match(r"^rclone\s+v(\d+\.\d+\.\d+)\b", text)
        if m:
            return m.group(1)
        print(
            f"Warning: unexpected downloads.rclone.org/version.txt format: {text!r}; falling back to GitHub API",
            file=sys.stderr,
        )
    except RuntimeError as err:
        print(
            f"Warning: failed to read downloads.rclone.org/version.txt ({err}); falling back to GitHub API",
            file=sys.stderr,
        )

    release = fetch_json("https://api.github.com/repos/rclone/rclone/releases/latest")
    tag = str(release.get("tag_name", "")).lstrip("v")  # type: ignore[union-attr]
    if not re.match(r"^\d+\.\d+\.\d+$", tag):
        raise RuntimeError(f"Unexpected rclone release tag: {tag!r}")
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


def current_golangci_lint_version() -> str:
    ver = read_text(GOLANGCI_VERSION_FILE).strip()
    if not re.match(r"^v\d+\.\d+\.\d+$", ver):
        raise RuntimeError(f"Invalid or missing version in {GOLANGCI_VERSION_FILE.name}: {ver!r}")
    return ver


def latest_golangci_lint_version(cur_major: int) -> tuple[str | None, str | None]:
    releases = fetch_json("https://api.github.com/repos/golangci/golangci-lint/releases?per_page=30")
    best_same_major: tuple[int, int, int] | None = None
    best_newer_major: tuple[int, int, int] | None = None
    for rel in releases:  # type: ignore[union-attr]
        if rel.get("draft") or rel.get("prerelease"):
            continue
        tag = str(rel.get("tag_name", "")).strip()
        m = re.match(r"^v(\d+)\.(\d+)\.(\d+)$", tag)
        if not m:
            continue
        candidate = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if candidate[0] == cur_major:
            if best_same_major is None or candidate > best_same_major:
                best_same_major = candidate
        elif candidate[0] > cur_major:
            if best_newer_major is None or candidate > best_newer_major:
                best_newer_major = candidate
    same_str = (
        f"v{best_same_major[0]}.{best_same_major[1]}.{best_same_major[2]}"
        if best_same_major is not None
        else None
    )
    newer_str = (
        f"v{best_newer_major[0]}.{best_newer_major[1]}.{best_newer_major[2]}"
        if best_newer_major is not None
        else None
    )
    return same_str, newer_str


def update_go(dry_run: bool) -> tuple[str, str | None]:
    cur = current_go_version()
    latest = latest_go_minor()
    if parse_version(latest) <= parse_version(cur):
        return cur, None

    if not docker_tag_exists("library/golang", f"{latest}-alpine"):
        print(
            f"Warning: skipping Go {latest} because Docker image golang:{latest}-alpine is not available yet",
            file=sys.stderr,
        )
        return cur, None

    go_mod = re.sub(
        r"^(go\s+)\d+\.\d+(\.\d+)?",
        rf"\g<1>{latest}",
        read_text(GO_MOD),
        count=1,
        flags=re.MULTILINE,
    )
    # Remove any pinned older toolchain directive so go.mod remains consistent with the new Go minor.
    go_mod = re.sub(r"^toolchain\s+go\S+\n", "", go_mod, flags=re.MULTILINE)
    dockerfile = re.sub(
        r"golang:\d+\.\d+(?:\.\d+)?-alpine",
        f"golang:{latest}-alpine",
        read_text(DOCKERFILE),
    )

    write_text(GO_MOD, go_mod, dry_run)
    write_text(DOCKERFILE, dockerfile, dry_run)
    return latest, f"Go: `{cur}` -> `{latest}`"


def update_node(dry_run: bool) -> tuple[str, str | None]:
    cur = current_node_version()
    latest = latest_node_major()
    if int(latest) <= int(cur):
        return cur, None

    if not docker_tag_exists("library/node", f"{latest}-alpine"):
        print(
            f"Warning: skipping Node.js {latest} because Docker image node:{latest}-alpine is not available yet",
            file=sys.stderr,
        )
        return cur, None

    dockerfile = re.sub(
        r"node:\d+-alpine",
        f"node:{latest}-alpine",
        read_text(DOCKERFILE),
    )

    write_text(DOCKERFILE, dockerfile, dry_run)
    return latest, f"Node.js: `{cur}` -> `{latest}`"


def update_rclone(dry_run: bool) -> tuple[str, str | None]:
    cur = current_rclone_version()
    latest = latest_rclone_version()
    if parse_version(latest) <= parse_version(cur):
        return cur, None

    sha_url = f"https://downloads.rclone.org/v{latest}/SHA256SUMS"
    if not url_exists(sha_url):
        print(
            f"Warning: skipping rclone {latest} because {sha_url} is not available yet",
            file=sys.stderr,
        )
        return cur, None

    if not docker_tag_exists("rclone/rclone", latest):
        print(
            f"Warning: skipping rclone {latest} because Docker image rclone/rclone:{latest} is not available yet",
            file=sys.stderr,
        )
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

    write_text(DOCKERFILE, dockerfile, dry_run)
    write_text(MAKEFILE, makefile, dry_run)
    return latest, f"rclone: `{cur}` -> `{latest}`"


def update_golangci_lint(dry_run: bool) -> tuple[str, str | None, str | None]:
    cur = current_golangci_lint_version()
    cur_major = parse_version(cur)[0]
    latest, newer_major = latest_golangci_lint_version(cur_major)
    major_notice = (
        f"- `golangci-lint`: `{cur}` -> `{newer_major}` (requires `.golangci.yml` review)"
        if newer_major
        else None
    )
    if latest is None:
        print(
            f"Warning: could not find a stable golangci-lint v{cur_major}.x release",
            file=sys.stderr,
        )
        return cur, None, major_notice
    if parse_version(latest) <= parse_version(cur):
        return cur, None, major_notice

    write_text(GOLANGCI_VERSION_FILE, f"{latest}\n", dry_run)
    return latest, f"golangci-lint: `{cur}` -> `{latest}`", major_notice


def _git_output(*args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout


def _summarize_go_mod_diff(diff_text: str) -> list[str]:
    removed: dict[str, str] = {}
    added: dict[str, str] = {}
    pattern = re.compile(r"^([+-])\s+(\S+)\s+(v\S+)")
    for line in diff_text.splitlines():
        if line.startswith(("---", "+++")):
            continue
        m = pattern.match(line)
        if not m:
            continue
        sign, mod, ver = m.groups()
        if sign == "-":
            removed[mod] = ver
        else:
            added[mod] = ver
    items: list[str] = []
    for mod in sorted(set(removed) | set(added)):
        old, new = removed.get(mod), added.get(mod)
        if old and new and old != new:
            items.append(f"`{mod}`: `{old}` -> `{new}`")
        elif new and not old:
            items.append(f"`{mod}`: added `{new}`")
        elif old and not new:
            items.append(f"`{mod}`: removed `{old}`")
    return items


def _summarize_package_json_diff() -> list[str]:
    pkg_path = ROOT / "web" / "package.json"
    if not pkg_path.exists():
        return []
    try:
        old_data = json.loads(_git_output("show", "HEAD:web/package.json"))
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return []
    new_data = json.loads(read_text(pkg_path))

    old_deps: dict[str, str] = {}
    new_deps: dict[str, str] = {}
    for section in ("dependencies", "devDependencies"):
        old_deps.update(old_data.get(section, {}))
        new_deps.update(new_data.get(section, {}))

    items: list[str] = []
    for pkg in sorted(set(old_deps) | set(new_deps)):
        old, new = old_deps.get(pkg), new_deps.get(pkg)
        if old and new and old != new:
            items.append(f"`{pkg}`: `{old}` -> `{new}`")
        elif new and not old:
            items.append(f"`{pkg}`: added `{new}`")
        elif old and not new:
            items.append(f"`{pkg}`: removed `{old}`")
    return items


def _summarize_npm_majors(npm_majors_file: Path | None) -> list[str]:
    if npm_majors_file is None or not npm_majors_file.exists():
        return []
    try:
        data = json.loads(read_text(npm_majors_file))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict) or not data:
        return []

    cur_deps: dict[str, str] = {}
    pkg_path = ROOT / "web" / "package.json"
    if pkg_path.exists():
        try:
            pkg_data = json.loads(read_text(pkg_path))
            for section in ("dependencies", "devDependencies"):
                cur_deps.update(pkg_data.get(section, {}))
        except (OSError, json.JSONDecodeError):
            pass

    items: list[str] = []
    for pkg in sorted(data):
        new_ver = str(data[pkg])
        old_ver = cur_deps.get(pkg)
        if old_ver and old_ver != new_ver:
            items.append(f"`{pkg}`: `{old_ver}` -> `{new_ver}`")
        elif not old_ver:
            items.append(f"`{pkg}`: `{new_ver}`")
    return items


def summarize_git_diff(
    npm_majors_file: Path | None = None,
    major_notice: str = "",
) -> tuple[bool, str, str]:
    status_lines = [line for line in _git_output("status", "--porcelain").splitlines() if line.strip()]
    if not status_lines:
        changed = False
        dep_summary = "No dependency changes."
    else:
        changed = True
        lines: list[str] = []
        go_items = _summarize_go_mod_diff(_git_output("diff", "-U0", "--", "go.mod"))
        if go_items:
            lines.append("#### Go Modules")
            lines.extend(f"- {item}" for item in go_items)

        npm_items = _summarize_package_json_diff()
        if npm_items:
            if lines:
                lines.append("")
            lines.append("#### npm Packages")
            lines.extend(f"- {item}" for item in npm_items)

        changed_files = [entry[3:] for entry in status_lines if len(entry) > 3]
        if not lines:
            lines.append("Updated files:")
            lines.extend(f"- `{path}`" for path in changed_files)
        else:
            lines.append("")
            lines.append(f"Modified files: {', '.join(f'`{path}`' for path in changed_files)}")
        dep_summary = "\n".join(lines)

    major_lines: list[str] = []
    if major_notice.strip():
        major_lines.extend(major_notice.strip().splitlines())
    for item in _summarize_npm_majors(npm_majors_file):
        major_lines.append(f"- {item}")

    if major_lines:
        major_updates = "### Available Major Updates (Manual Review)\n" + "\n".join(major_lines)
    else:
        major_updates = ""

    return changed, dep_summary, major_updates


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
    parser.add_argument("--update-golangci-lint", action="store_true", help="Check and update golangci-lint version")
    parser.add_argument("--current-only", action="store_true", help="Only emit current versions without checking upstream")
    parser.add_argument("--summarize-diff", action="store_true", help="Emit git change status and dependency summary")
    parser.add_argument("--npm-majors-file", type=Path, default=None, help="Optional JSON output from npm-check-updates --jsonUpgraded")
    parser.add_argument("--major-notice", default="", help="Optional newline-separated major update notices from version check")
    parser.add_argument("--dry-run", action="store_true", help="Print changes without modifying files")
    args = parser.parse_args()

    if args.summarize_diff:
        changed, dep_summary, major_updates = summarize_git_diff(
            args.npm_majors_file,
            args.major_notice,
        )
        print(dep_summary)
        if major_updates:
            print()
            print(major_updates)
        set_github_output(
            {
                "changed": "true" if changed else "false",
                "dep_summary": dep_summary,
                "major_updates": major_updates,
            }
        )
        return 0

    run_all = not (
        args.update_go
        or args.update_node
        or args.update_rclone
        or args.update_golangci_lint
        or args.current_only
    )
    changes: list[str] = []
    major_notices: list[str] = []

    go_ver = current_go_version()
    node_ver = current_node_version()
    rclone_ver = current_rclone_version()
    golangci_ver = current_golangci_lint_version()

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

        if args.update_golangci_lint or run_all:
            golangci_ver, msg, notice = update_golangci_lint(args.dry_run)
            if msg:
                changes.append(msg)
            if notice:
                major_notices.append(notice)

    summary = "\n".join(f"- {c}" for c in changes) if changes else "No toolchain version updates needed."
    print(summary)
    set_github_output(
        {
            "go_version": go_ver,
            "node_version": node_ver,
            "rclone_version": rclone_ver,
            "golangci_lint_version": golangci_ver,
            "major_notice": "\n".join(major_notices),
            "toolchain_summary": summary,
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
