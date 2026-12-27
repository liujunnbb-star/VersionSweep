"""Tests for the VersionSweep old-version and duplicate cleanup tool."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "version-sweep" / "scripts" / "version_sweep.py"
spec = importlib.util.spec_from_file_location("version_sweep", SCRIPT)
vs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vs)

BASE = 1_700_000_000


def write(root, rel, content="data", mtime=BASE):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def build(files):
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    for rel, (content, mtime) in files.items():
        write(root, rel, content, mtime)
    return temp, root


class VersionSweepTests(unittest.TestCase):
    def test_split_version_patterns(self):
        cases = {
            "paper_v1.md": (("paper", ".md"), ["v1"]),
            "paper_old.md": (("paper", ".md"), ["old"]),
            "报告_副本.csv": (("报告", ".csv"), ["副本"]),
            "notes.txt": (("notes", ".txt"), []),
            "report.pdf.bak": (("report", ".pdf"), [".bak"]),
            "data (1).csv": (("data", ".csv"), ["(1)"]),
            "paper_old_v1.md": (("paper", ".md"), ["old", "v1"]),
        }
        for name, (base, tokens) in cases.items():
            got_base, got_tokens = vs.split_version(Path(name))
            self.assertEqual(got_base, base, name)
            self.assertEqual(set(got_tokens), set(tokens), name)

    def test_version_group_keeps_newest(self):
        temp, root = build({
            "paper_v1.md": ("one", BASE),
            "paper_v2.md": ("two", BASE + 10),
            "paper_v3.md": ("three", BASE + 20),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        self.assertEqual(report["summary"]["groups"], 1)
        group = report["groups"][0]
        self.assertEqual(group["recommended_keep"], "paper_v3.md")
        self.assertEqual([i["file"] for i in report["issues"] if i["code"] == "OLD_VERSION"], ["paper_v1.md", "paper_v2.md"])
        self.assertEqual(sorted(i["path"] for i in report["plan"]), ["paper_v1.md", "paper_v2.md"])

    def test_canonical_preferred_over_newer_backup(self):
        temp, root = build({
            "notes.txt": ("same", BASE),
            "notes_backup.txt": ("same", BASE + 100),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        group = report["groups"][0]
        self.assertEqual(group["recommended_keep"], "notes.txt")
        self.assertEqual([i["path"] for i in report["plan"]], ["notes_backup.txt"])

    def test_duplicate_across_directories_and_same_basename(self):
        temp, root = build({
            "a/data.csv": ("same", BASE),
            "b/data_copy.csv": ("same", BASE + 10),
            "c/data.csv": ("same", BASE + 20),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(report["duplicates"][0]["keep"], "c/data.csv")
        self.assertEqual(report["summary"]["groups"], 0)
        self.assertEqual(sorted(i["path"] for i in report["plan"]), ["a/data.csv", "b/data_copy.csv"])

    def test_single_backup_warning_without_plan(self):
        temp, root = build({"report_old.pdf": ("pdf", BASE)})
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        self.assertEqual([i["code"] for i in report["issues"]], ["BACKUP_FILE"])
        self.assertEqual(report["plan"], [])

    def test_skip_dirs(self):
        temp, root = build({
            ".git/paper_v1.md": ("a", BASE),
            "node_modules/x/paper_old.md": ("b", BASE),
            "__pycache__/paper_old.md": ("c", BASE),
            "paper.md": ("d", BASE),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        self.assertEqual(report["summary"]["files_scanned"], 1)
        self.assertEqual(report["summary"]["groups"], 0)

    def test_archive_dry_run_does_not_move(self):
        temp, root = build({
            "paper_v1.md": ("one", BASE),
            "paper_v2.md": ("two", BASE + 10),
        })
        target = root / "archive-out"
        try:
            with redirect_stdout(io.StringIO()):
                code = vs.archive_files(root, target, apply_changes=False)
            self.assertEqual(code, 0)
            self.assertTrue((root / "paper_v1.md").exists())
            self.assertTrue((root / "paper_v2.md").exists())
            self.assertFalse(target.exists())
        finally:
            temp.cleanup()

    def test_archive_apply_moves_and_writes_manifest(self):
        temp, root = build({
            "paper_v1.md": ("one", BASE),
            "paper_v2.md": ("two", BASE + 10),
            "notes.txt": ("same", BASE),
            "notes_backup.txt": ("same", BASE + 20),
        })
        target = root / "archive-out"
        try:
            with redirect_stdout(io.StringIO()):
                code = vs.archive_files(root, target, apply_changes=True)
            self.assertEqual(code, 0)
            self.assertFalse((root / "paper_v1.md").exists())
            self.assertTrue((root / "paper_v2.md").exists())
            self.assertTrue((target / "paper_v1.md").exists())
            self.assertTrue((target / "notes_backup.txt").exists())
            self.assertTrue((root / "notes.txt").exists())
            manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            moved = sorted(item["path"] for item in manifest["moves"])
            self.assertEqual(moved, ["notes_backup.txt", "paper_v1.md"])
            for item in manifest["moves"]:
                self.assertEqual(len(item["sha256"]), 64)
        finally:
            temp.cleanup()

    def test_archive_target_collision(self):
        temp, root = build({
            "paper_v1.md": ("one", BASE),
            "paper_v2.md": ("two", BASE + 10),
        })
        target = root / "archive-out"
        target.mkdir()
        (target / "paper_v1.md").write_text("existing", encoding="utf-8")
        try:
            with redirect_stdout(io.StringIO()):
                code = vs.archive_files(root, target, apply_changes=True)
            self.assertEqual(code, 0)
            self.assertTrue((target / "paper_v1.md").exists())
            self.assertTrue((target / "paper_v1.md.1").exists())
            manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["moves"][0]["archived_to"].endswith("paper_v1.md.1"), True)
        finally:
            temp.cleanup()

    def test_html_escaping(self):
        temp, root = build({
            "a&b_v1.md": ("one", BASE),
            "a&b_v2.md": ("two", BASE + 10),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        html = vs.render_html(report)
        self.assertIn("a&amp;b_v2.md", html)
        self.assertNotIn("a&b_v2.md", html)

    def test_unicode_filenames(self):
        temp, root = build({
            "报告_v1.md": ("一", BASE),
            "报告_v2.md": ("二", BASE + 10),
        })
        try:
            report = vs.analyze(root)
        finally:
            temp.cleanup()
        self.assertEqual(report["groups"][0]["recommended_keep"], "报告_v2.md")
        self.assertEqual([i["path"] for i in report["plan"]], ["报告_v1.md"])

    def test_cli_exit_codes_and_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            clean = root / "clean"
            write(clean, "data.csv", "a,b\n1,2\n")
            out = root / "out"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "audit", str(clean), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(
                set(report["summary"]),
                {"files_scanned", "groups", "duplicates", "warnings", "infos", "archive_candidates"},
            )
            self.assertIn("VERSION SWEEP", (out / "report.html").read_text(encoding="utf-8"))

            messy = root / "messy"
            write(messy, "paper_v1.md", "one", BASE)
            write(messy, "paper_v2.md", "two", BASE + 10)
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "audit", str(messy), "--out", str(root / "out2")],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "scan", str(messy)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Archive plan", proc.stdout)

            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "audit", str(root / "missing")],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("Input error", proc.stderr)


if __name__ == "__main__":
    unittest.main()
