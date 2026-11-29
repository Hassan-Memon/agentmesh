#!/usr/bin/env python3
"""Ingest the repository's Markdown docs into the knowledge base over the public HTTP API.

    python infra/ingest_docs.py                      # docs/ -> http://localhost:4000
    python infra/ingest_docs.py --gateway https://my-gateway.example --paths docs README.md

Standard library only. It is safe to run as often as you like: the API is idempotent per
source, so unchanged files report "unchanged" and cost no embedding work, and edited files
are replaced. A file over the document size limit is reported and skipped (HTTP 400/413).

Files that git ignores (.gitignore, .git/info/exclude, global excludes) are skipped, so
local-only notes kept inside the repo folder never reach the knowledge base. Pass
--include-ignored to index them anyway.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def post(url: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(  # noqa: S310 - URL comes from the operator
        url, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read())
        except json.JSONDecodeError:
            return exc.code, {"message": exc.reason}


def title_of(path: Path, text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()[:200]
    return path.stem.replace("-", " ")


def git_ignored(files: list[Path]) -> set[Path]:
    """The subset of `files` that git ignores. Empty if git is unavailable (then nothing is skipped)."""
    if not files:
        return set()
    try:
        # -z: NUL-separated paths in and out, as bytes. Text mode turns "\n" into "\r\n" on Windows
        # (git then sees "file.md\r" and matches nothing), and git quotes unusual paths in line mode.
        result = subprocess.run(  # noqa: S603 - fixed command, paths passed on stdin
            ["git", "-C", str(REPO_ROOT), "check-ignore", "-z", "--stdin"],  # noqa: S607
            input=b"\0".join(p.relative_to(REPO_ROOT).as_posix().encode() for p in files),
            capture_output=True,
            check=False,
        )
    except OSError:
        print("git not found; not filtering ignored files", file=sys.stderr)
        return set()
    # Exit 0: some paths ignored, 1: none ignored, 128: not a repository or another error.
    if result.returncode not in (0, 1):
        error = result.stderr.decode(errors="replace").strip()
        print(f"git check-ignore failed ({error}); not filtering", file=sys.stderr)
        return set()
    return {(REPO_ROOT / name.decode()).resolve() for name in result.stdout.split(b"\0") if name}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gateway", default="http://localhost:4000")
    parser.add_argument(
        "--paths", nargs="+", default=["docs"], help="files or directories, relative to the repo"
    )
    parser.add_argument("--include-ignored", action="store_true", help="also index files that git ignores")
    args = parser.parse_args()

    files: list[Path] = []
    for raw in args.paths:
        path = (REPO_ROOT / raw).resolve()
        files += sorted(path.rglob("*.md")) if path.is_dir() else [path]
    if not args.include_ignored:
        ignored = git_ignored(files)
        if ignored:
            files = [f for f in files if f.resolve() not in ignored]
            print(f"skipping {len(ignored)} file(s) that git ignores (use --include-ignored to index them)")
    if not files:
        print("no Markdown files found", file=sys.stderr)
        return 1

    outcomes: Counter[str] = Counter()
    chunks = 0
    started = time.perf_counter()
    for path in files:
        source = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        status, body = post(
            f"{args.gateway.rstrip('/')}/knowledge/documents",
            {"title": title_of(path, text), "source": source, "text": text},
        )
        if status == 200:
            outcomes[body["outcome"]] += 1
            if body["outcome"] != "unchanged":  # unchanged documents cost no embedding work
                chunks += body["chunks"]
            print(f"  {body['outcome']:<9} {body['chunks']:>3} chunks  {source}")
        else:
            outcomes["rejected"] += 1
            message = body.get("message")
            print(f"  rejected  HTTP {status}  {source}: {message}", file=sys.stderr)

    status, stats = 0, {}
    try:
        with urllib.request.urlopen(f"{args.gateway.rstrip('/')}/knowledge/stats", timeout=30) as response:  # noqa: S310
            stats = json.loads(response.read())
    except OSError:
        pass
    summary = ", ".join(f"{count} {name}" for name, count in sorted(outcomes.items()))
    print(f"{len(files)} files in {time.perf_counter() - started:.1f}s: {summary}; {chunks} chunks embedded")
    if stats:
        print(
            f"knowledge base: {stats['documents']} documents, {stats['chunks']} chunks, "
            f"model {stats['embeddingModel']}, floor {stats['minScore']}"
        )
    succeeded = outcomes["inserted"] or outcomes["unchanged"] or outcomes["replaced"]
    return 1 if outcomes["rejected"] and not succeeded else 0


if __name__ == "__main__":
    raise SystemExit(main())
