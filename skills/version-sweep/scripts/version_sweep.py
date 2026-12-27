"""VersionSweep | find old versions and duplicate files, then archive safely.

Offline, Python 3.9+ standard library only. Never deletes files; archiving is
dry-run by default and only moves files into a separate archive directory when
--apply is passed.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from html import escape
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode"}
VERSION_TOKEN_RE = re.compile(
    r"(?i)(?:[_\-. ](?:v\d+(?:[.\-]\d+)*|old|backup|bak|copy|final|new|tmp|orig|draft|"
    r"修订|修改|最终|终稿|备份|副本|版本\d*|第?[一二三四五六七八九十\d]+版|\(\d+\)))$"
)
RELATED_DIR_RE = re.compile(r"(?:^|/)(?:old|backup|bak|archive|archives|历史版本|旧版本)(?:/|$)", re.IGNORECASE)


def split_version(path):
    """Return (base_key, tokens); base_key is (normalized_stem, suffix)."""
    name = path.name
    tokens = []
    for ext in (".bak", ".tmp", ".orig"):
        if name.lower().endswith(ext):
            tokens.append(ext)
            name = name[:-len(ext)]
            break
    if name.endswith("~"):
        tokens.append("~")
        name = name[:-1]
    inner = Path(name)
    stem = inner.stem
    suffix = inner.suffix.lower()
    while True:
        match = VERSION_TOKEN_RE.search(stem)
        if not match:
            break
        tokens.append(match.group(0).strip("_.- "))
        stem = stem[:match.start()]
    stem = stem.strip("_.- ").lower() or "file"
    return (stem, suffix), tokens


def sha256_of(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(root, exclude=None):
    files = []
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        keep = []
        for name in sorted(dirnames):
            child = current / name
            if name in SKIP_DIRS:
                continue
            if exclude is not None:
                try:
                    if child.resolve() == exclude.resolve() or child.resolve().is_relative_to(exclude.resolve()):
                        continue
                except (OSError, ValueError):
                    pass
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            path = current / name
            if path.is_symlink():
                continue
            if exclude is not None:
                try:
                    if path.resolve().is_relative_to(exclude.resolve()):
                        continue
                except (OSError, ValueError):
                    pass
            files.append(path)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def file_record(path, root):
    stat = path.stat()
    return {
        "path": path.relative_to(root).as_posix(),
        "size": stat.st_size,
        "mtime": int(stat.st_mtime),
        "mtime_iso": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        "sha256": sha256_of(path),
    }


def keep_key(record, base):
    """Prefer a canonical (unversioned) name, then newest mtime, then shorter path."""
    tokens = base["_tokens"].get(record["path"], [])
    canonical = 1 if tokens else 0
    return (canonical, -record["mtime"], len(record["path"]), record["path"])


def analyze(root, exclude=None):
    root = Path(root)
    if not root.exists() or not root.is_dir():
        raise ValueError(f"directory not found: {root}")
    paths = collect_files(root, exclude=exclude)
    records = []
    all_groups = {}
    duplicate_groups = {}
    for path in paths:
        record = file_record(path, root)
        base, tokens = split_version(path)
        record["_base"] = base
        record["_tokens"] = tokens
        record["_parent"] = path.relative_to(root).parent.as_posix()
        records.append(record)
        group_key = (record["_parent"], base[0], base[1])
        all_groups.setdefault(group_key, []).append(record)
        if record["size"] > 0:
            duplicate_groups.setdefault(record["sha256"], []).append(record)

    issues = []
    plan = {}
    groups = []
    duplicates = []
    duplicate_extra = set()
    for digest, items in sorted(duplicate_groups.items()):
        if len(items) < 2:
            continue
        items = sorted(items, key=lambda r: r["path"])
        base = {"_tokens": {r["path"]: r["_tokens"] for r in items}}
        keep = sorted(items, key=lambda r: keep_key(r, base))[0]
        duplicates.append({
            "sha256": digest,
            "files": [r["path"] for r in items],
            "keep": keep["path"],
        })
        for record in items:
            if record["path"] != keep["path"]:
                duplicate_extra.add(record["path"])

    version_groups = {
        key: items for key, items in all_groups.items()
        if len(items) > 1
        or (any(r["_tokens"] for r in items) and items[0]["path"] not in duplicate_extra)
    }
    for (parent, stem, suffix), items in sorted(version_groups.items()):
        items = sorted(items, key=lambda r: r["path"])
        base = {"_tokens": {r["path"]: r["_tokens"] for r in items}}
        keep = sorted(items, key=lambda r: keep_key(r, base))[0]
        display_base = (parent + "/" if parent != "." else "") + stem + suffix
        group = {
            "base": display_base,
            "files": [
                {"path": r["path"], "size": r["size"], "mtime": r["mtime"],
                 "mtime_iso": r["mtime_iso"], "sha256": r["sha256"],
                 "keep": r["path"] == keep["path"]}
                for r in items
            ],
            "recommended_keep": keep["path"],
        }
        groups.append(group)
        if len(items) > 1:
            for record in items:
                if record["path"] == keep["path"]:
                    continue
                reason = f"older version in group '{group['base']}' (keeping '{keep['path']}')"
                plan.setdefault(record["path"], reason)
                issues.append(issue(
                    "WARN", "OLD_VERSION", record["path"],
                    reason, "Archive the older version or confirm it is still the authoritative copy.",
                ))
        else:
            record = items[0]
            if record["path"] not in duplicate_extra:
                issues.append(issue(
                    "WARN", "BACKUP_FILE", record["path"],
                    "filename looks like a version/backup copy but no other version was found; review manually",
                    "Rename it if it is current, or archive it if it is an old copy.",
                ))

    for dup in duplicates:
        keep_path = dup["keep"]
        items = [r for r in records if r["path"] in dup["files"]]
        for record in items:
            if record["path"] == keep_path:
                continue
            reason = f"identical content to '{keep_path}'"
            plan.setdefault(record["path"], reason)
            issues.append(issue(
                "WARN", "DUPLICATE_CONTENT", record["path"],
                reason, "Remove or archive the duplicate; keep one authoritative copy.",
            ))

    issues.sort(key=lambda item: (item["file"], item["code"]))
    plan_list = [
        {"path": path, "reason": reason}
        for path, reason in sorted(plan.items())
    ]
    by_path = {r["path"]: r for r in records}
    for item in plan_list:
        item["sha256"] = by_path[item["path"]]["sha256"]
        item["size"] = by_path[item["path"]]["size"]
    return {
        "root": root.name or ".",
        "summary": {
            "files_scanned": len(records),
            "groups": len(groups),
            "duplicates": len(duplicates),
            "warnings": sum(1 for i in issues if i["severity"] == "WARN"),
            "infos": sum(1 for i in issues if i["severity"] == "INFO"),
            "archive_candidates": len(plan_list),
        },
        "groups": groups,
        "duplicates": duplicates,
        "issues": issues,
        "plan": plan_list,
    }


def issue(severity, code, file, message, hint):
    return {"severity": severity, "code": code, "file": file, "message": message, "hint": hint}


def render_html(report):
    def h(value):
        return escape(str(value), quote=True)
    s = report["summary"]
    head = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VersionSweep · Audit</title><style>
*{box-sizing:border-box}body{margin:0 auto;padding:5vw 4vw;max-width:1120px;font:15px/1.55 system-ui,sans-serif;color:#1e2a2d;background:#faf8f2}
header{font:bold 13px/1.2 ui-monospace,Consolas,monospace;letter-spacing:2.4px;color:#0b6158}
h1{font:normal clamp(30px,5vw,50px) Georgia,serif;margin:18px 0 6px}p,small{color:#58686b}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:22px 0}
.card{background:#fff;border:1px solid #e2ded2;border-radius:10px;padding:14px 16px}
.card b{display:block;font:700 28px/1.1 Georgia,serif;margin-bottom:4px}
.card span{font:600 11px/1.3 ui-monospace,Consolas,monospace;letter-spacing:1.2px;color:#6a787a}
section{margin:30px 0}h2{font:normal 24px/1.2 Georgia,serif;margin:0 0 12px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2ded2;font-size:14px}
th,td{padding:10px 12px;border-bottom:1px solid #ece8dc;text-align:left;vertical-align:top}
th{background:#f1eee4;font:600 11px/1.3 ui-monospace,Consolas,monospace;letter-spacing:1px;text-transform:uppercase;color:#526265}
code{font-family:ui-monospace,Consolas,monospace}.keep{color:#0b6158;font-weight:700}.old{color:#9a6a00}
.note{background:#fff;border-left:3px solid #0b6158;padding:12px 16px;margin:18px 0;color:#4c5c5f}
.table-wrap{overflow-x:auto}@media(max-width:760px){th,td{padding:8px;font-size:13px}}</style>
<header>◩ &nbsp; VERSION SWEEP &nbsp; / &nbsp; AUDIT</header><h1>Which files are old copies?</h1>
<p>Scanned <b>""" + str(s["files_scanned"]) + """</b> file(s) in <b>""" + h(report["root"]) + """</b>.
Nothing is deleted; archiving is dry-run unless <code>--apply</code> is passed.</p>"""
    cards = '<div class="cards">'
    cards += f'<div class="card"><b>{s["groups"]}</b><span>VERSION GROUPS</span></div>'
    cards += f'<div class="card"><b>{s["duplicates"]}</b><span>DUPLICATE SETS</span></div>'
    cards += f'<div class="card"><b>{s["archive_candidates"]}</b><span>ARCHIVE CANDIDATES</span></div>'
    cards += f'<div class="card"><b>{s["warnings"]}</b><span>WARNINGS</span></div>'
    cards += "</div>"
    group_rows = []
    for group in report["groups"]:
        files = "<br>".join(
            f'<span class="{"keep" if f["keep"] else "old"}">{"KEEP" if f["keep"] else "OLD"}</span> '
            f'<code>{h(f["path"])}</code> <small>{h(f["mtime_iso"])}</small>'
            for f in group["files"]
        )
        group_rows.append(f'<tr><td><code>{h(group["base"])}</code></td><td>{files}</td></tr>')
    groups_html = ('<section><h2>Version groups</h2><div class="table-wrap"><table><thead><tr>'
                   '<th>Base name</th><th>Files (KEEP / OLD)</th></tr></thead><tbody>'
                   + ("".join(group_rows) or '<tr><td colspan="2">No version groups.</td></tr>')
                   + "</tbody></table></div></section>")
    dup_rows = []
    for dup in report["duplicates"]:
        dup_rows.append(f'<tr><td><code>{h(dup["keep"])}</code></td><td><code>{h(" ; ".join(dup["files"]))}</code></td></tr>')
    dups_html = ('<section><h2>Duplicate content</h2><div class="table-wrap"><table><thead><tr>'
                 '<th>Keep</th><th>Identical files</th></tr></thead><tbody>'
                 + ("".join(dup_rows) or '<tr><td colspan="2">No duplicate content.</td></tr>')
                 + "</tbody></table></div></section>")
    issue_rows = []
    for item in report["issues"]:
        issue_rows.append(
            f'<tr><td><code>{h(item["code"])}</code></td><td><code>{h(item["file"])}</code></td>'
            f'<td>{h(item["message"])}</td><td>{h(item["hint"])}</td></tr>'
        )
    issues_html = ('<section><h2>Findings</h2><div class="table-wrap"><table><thead><tr>'
                   '<th>Code</th><th>File</th><th>Finding</th><th>Suggested action</th></tr></thead><tbody>'
                   + ("".join(issue_rows) or '<tr><td colspan="4">No old versions or duplicates found.</td></tr>')
                   + "</tbody></table></div></section>")
    plan_rows = []
    for item in report["plan"]:
        plan_rows.append(
            f'<tr><td><code>{h(item["path"])}</code></td><td>{h(item["reason"])}</td>'
            f'<td>{item["size"]}</td><td><code>{h(item["sha256"][:12])}</code></td></tr>'
        )
    plan_html = ('<section><h2>Archive plan (dry run)</h2><div class="table-wrap"><table><thead><tr>'
                 '<th>File</th><th>Reason</th><th>Bytes</th><th>SHA-256</th></tr></thead><tbody>'
                 + ("".join(plan_rows) or '<tr><td colspan="4">Nothing to archive.</td></tr>')
                 + "</tbody></table></div></section>")
    tail = """<div class="note">Heuristic filename/hash analysis. Confirm the keep choice before
archiving; reports contain file names and hashes—keep private reports local.
Use <code>archive --apply</code> only after reviewing the dry-run plan.
<br><br>基于文件名与哈希的启发式分析。归档前请确认保留项；报告含文件名与哈希，请留在本地。
先查看 dry-run 计划，确认后再加 <code>--apply</code>。</div></html>"""
    return head + cards + groups_html + dups_html + issues_html + plan_html + tail


def print_plan(report):
    s = report["summary"]
    print(f"FILES {s['files_scanned']}  GROUPS {s['groups']}  DUPLICATES {s['duplicates']}  WARN {s['warnings']}")
    for item in report["issues"]:
        print(f"  WARN {item['code']} {item['file']} — {item['message']}")
    if report["plan"]:
        print("Archive plan (dry run):")
        for item in report["plan"]:
            print(f"  {item['path']} -> archive  [{item['reason']}]")
    else:
        print("Archive plan: nothing to archive.")


def archive_files(root, target, apply_changes=False):
    root = Path(root)
    target = Path(target)
    report = analyze(root, exclude=target if target.is_relative_to(root) else None)
    plan = report["plan"]
    if not plan:
        print("Nothing to archive.")
        return 0
    moves = []
    for item in plan:
        rel = Path(item["path"])
        destination = target / rel
        print(f"{'MOVE' if apply_changes else 'DRY-RUN'} {rel.as_posix()} -> {destination}")
        if apply_changes:
            destination.parent.mkdir(parents=True, exist_ok=True)
            candidate = destination
            counter = 1
            while candidate.exists():
                candidate = destination.with_name(destination.name + f".{counter}")
                counter += 1
            shutil.move(str(root / rel), str(candidate))
            moves.append({
                "path": rel.as_posix(),
                "archived_to": candidate.as_posix(),
                "sha256": item["sha256"],
                "size": item["size"],
                "reason": item["reason"],
            })
    if apply_changes:
        manifest_path = target / "manifest.json"
        existing = []
        if manifest_path.exists():
            try:
                old = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(old, dict) and isinstance(old.get("moves"), list):
                    existing = old["moves"]
            except ValueError:
                pass
        manifest = {
            "archived_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": str(root),
            "moves": existing + moves,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Archived {len(moves)} file(s); manifest: {manifest_path}")
    else:
        print(f"Dry run: {len(plan)} file(s) would be archived. Re-run with --apply to move them.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="print version groups and duplicate sets")
    scan.add_argument("root", type=Path)
    audit_p = sub.add_parser("audit", help="write an HTML/JSON report")
    audit_p.add_argument("root", type=Path)
    audit_p.add_argument("--out", type=Path, default=Path("out"))
    archive_p = sub.add_parser("archive", help="dry-run or move archive candidates")
    archive_p.add_argument("root", type=Path)
    archive_p.add_argument("--target", type=Path, required=True)
    archive_p.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not args.root.exists() or not args.root.is_dir():
            raise ValueError(f"directory not found: {args.root}")
        if args.command == "scan":
            report = analyze(args.root)
            print_plan(report)
            return 0
        if args.command == "audit":
            report = analyze(args.root)
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            (args.out / "report.html").write_text(render_html(report), encoding="utf-8")
            print_plan(report)
            return 1 if report["summary"]["warnings"] else 0
        return archive_files(args.root, args.target, args.apply)
    except (OSError, ValueError) as error:
        print(f"Input error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
