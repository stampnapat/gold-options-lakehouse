"""The upload script's decisions, with the Databricks CLI replaced by a fake."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "upload_bulletin", Path(__file__).parents[1] / "scripts" / "upload_bulletin.py"
)
up = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(up)

VOLUME = "dbfs:/Volumes/c/bronze/landing/section64"


class FakeCli:
    def __init__(self, files=(), ls_rc=0, cp_rc=0):
        self.files, self.ls_rc, self.cp_rc, self.sent = list(files), ls_rc, cp_rc, []

    def __call__(self, args, **_):
        if "ls" in args:
            listing = [{"name": f, "is_directory": False} for f in self.files]
            out = json.dumps(listing) if self.ls_rc == 0 else ""
            return subprocess.CompletedProcess(args, self.ls_rc, out, "token expired")
        self.sent.append(args[-1].rsplit("/", 1)[-1])
        return subprocess.CompletedProcess(args, self.cp_rc, "", "disk full")


def run_upload(cli, names, force=False):
    pdfs = [Path(f"/dl/{n}") for n in names]
    return up.upload(pdfs, VOLUME, ["databricks"], force=force, run=cli,
                     name_of=lambda p: p.name)  # fmt: skip


def test_corrected_final_gets_its_own_file():
    cli = FakeCli(["2026-11-09_FINAL_217.pdf"])
    assert run_upload(cli, ["2026-11-09_FINAL_217.pdf", "2026-11-09_FINAL_218.pdf"]) == 0
    assert cli.sent == ["2026-11-09_FINAL_218.pdf"]


def test_pre_number_file_blocks_a_duplicate_unless_forced():
    cli = FakeCli(["2026-11-09_FINAL.pdf"])
    run_upload(cli, ["2026-11-09_FINAL_217.pdf"])
    assert cli.sent == []
    run_upload(cli, ["2026-11-09_FINAL_218.pdf"], force=True)
    assert cli.sent == ["2026-11-09_FINAL_218.pdf"]


def test_preliminary_does_not_block_final():
    cli = FakeCli(["2026-11-09_PRELIMINARY.pdf"])
    run_upload(cli, ["2026-11-09_FINAL_217.pdf"])
    assert cli.sent == ["2026-11-09_FINAL_217.pdf"]


def test_failed_listing_stops_before_any_upload():
    cli = FakeCli(ls_rc=1)
    with pytest.raises(up.UploadError, match="cannot list"):
        run_upload(cli, ["2026-11-09_FINAL_217.pdf"])
    assert cli.sent == []


def test_failed_copy_stops_with_its_message():
    with pytest.raises(up.UploadError, match="disk full"):
        run_upload(FakeCli(cp_rc=1), ["2026-11-09_FINAL_217.pdf"])


def test_legacy_name_drops_the_bulletin_number():
    assert up.legacy_name("2026-11-09_FINAL_217.pdf") == "2026-11-09_FINAL.pdf"
