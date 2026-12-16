"""Upload hand-downloaded Section 64 PDFs to the landing volume.

The target name comes from the bulletin itself, never from the local file name:

    section64/<trade_date>_<FINAL|PRELIMINARY>_<bulletin number>.pdf

so a mislabeled download cannot land under the wrong date, and a corrected FINAL
(same date, higher bulletin number) gets its own file for silver to rank. A file
already in the volume is skipped, which keeps re-runs safe. Files uploaded before
the number was part of the name (`<trade_date>_<status>.pdf`) count as present for
that date and status; pass --force to upload a corrected bulletin next to one.
Uses the Databricks CLI, so `databricks auth login` must have been run.

    python scripts/upload_bulletin.py ~/Downloads/Section64_*.pdf
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from cme_bulletin.section64 import read_header

HOST = "https://dbc-abd11c35-2b32.cloud.databricks.com"
Run = Callable[..., subprocess.CompletedProcess]


class UploadError(RuntimeError):
    """Stop the whole upload with a message for the user."""


def target_name(pdf: Path) -> str:
    try:
        header = read_header(pdf)
    except Exception as exc:  # pdfplumber raises several types for non-PDF input
        raise ValueError(f"{pdf}: cannot read as PDF ({exc})") from exc
    if header.trade_date is None or header.status is None or header.bulletin_number is None:
        raise ValueError(
            f"{pdf}: not a Section 64 bulletin (no trade date, status or number on page 1)"
        )
    return f"{header.trade_date.isoformat()}_{header.status}_{header.bulletin_number}.pdf"


def legacy_name(name: str) -> str:
    """`2026-11-09_FINAL_217.pdf` -> `2026-11-09_FINAL.pdf`, the pre-number name."""
    return name.removesuffix(".pdf").rsplit("_", 1)[0] + ".pdf"


def existing(volume_dir: str, cli: list[str], run: Run = subprocess.run) -> set[str]:
    """File names in the volume folder. Raises instead of returning an empty set, so a
    failed listing can't make every file look new."""
    out = run([*cli, "fs", "ls", volume_dir, "--output", "json"], capture_output=True, text=True)
    if out.returncode != 0:
        raise UploadError(f"cannot list {volume_dir}: {out.stderr.strip() or out.stdout.strip()}")
    return {e["name"] for e in json.loads(out.stdout or "[]") if not e.get("is_directory")}


def decide(name: str, present: set[str], *, force: bool) -> str | None:
    """Why `name` is skipped, or None to upload it."""
    if name in present:
        return "already uploaded"
    old = legacy_name(name)
    if old in present and not force:
        return f"{old} is there (uploaded before numbered names); --force adds this one"
    return None


def upload(
    pdfs: list[Path],
    volume_dir: str,
    cli: list[str],
    *,
    force: bool,
    run: Run = subprocess.run,
    name_of: Callable[[Path], str] = target_name,
) -> int:
    present = existing(volume_dir, cli, run)
    failed = False
    for pdf in pdfs:
        try:
            name = name_of(pdf)
        except ValueError as exc:
            print(f"SKIP  {exc}", file=sys.stderr)
            failed = True
            continue
        if reason := decide(name, present, force=force):
            print(f"HAVE  {pdf.name} -> {name}: {reason}")
            continue
        dest = f"{volume_dir}/{name}"
        sent = run([*cli, "fs", "cp", str(pdf), dest], capture_output=True, text=True)
        if sent.returncode != 0:
            raise UploadError(f"upload of {pdf.name} failed: {sent.stderr.strip()}")
        present.add(name)
        print(f"SENT  {pdf.name} -> {name}")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdfs", nargs="+", type=Path)
    ap.add_argument("--catalog", default="gold_options_dev")
    ap.add_argument("--profile", default="DEFAULT", help="Databricks CLI profile")
    ap.add_argument("--force", action="store_true", help="upload next to a pre-number file")
    args = ap.parse_args()

    cli = ["databricks", "--profile", args.profile]
    volume_dir = f"dbfs:/Volumes/{args.catalog}/bronze/landing/section64"
    try:
        auth = subprocess.run([*cli, "current-user", "me"], capture_output=True, text=True)
    except FileNotFoundError:
        print("The Databricks CLI is not installed (no `databricks` on PATH).", file=sys.stderr)
        return 2
    if auth.returncode != 0:
        print(
            "Databricks login failed or expired. Run:\n"
            f"  databricks auth login --host {HOST} --profile {args.profile}\n"
            "then run this script again.",
            file=sys.stderr,
        )
        return 2
    try:
        subprocess.run([*cli, "fs", "mkdir", volume_dir], check=True, capture_output=True)
        return upload(args.pdfs, volume_dir, cli, force=args.force)
    except (UploadError, subprocess.CalledProcessError) as exc:
        print(f"STOP  {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
