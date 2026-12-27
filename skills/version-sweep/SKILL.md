---
name: version-sweep
description: "Find old versions, backups, and duplicate files in a folder; recommend which copy to keep; and archive the rest safely with a dry-run plan and manifest. Use for 清理旧版本、去重文件、整理备份、版本文件检查、重复文件查找、归档旧稿、old version cleanup, duplicate file finder, backup cleanup or safe archive."
---

# VersionSweep

Find versioned/backup files and exact duplicate content, then archive the extras without deleting anything.

1. Confirm the target folder and whether the user wants an audit only or an actual archive. Ask before archiving when the folder contains current work.
2. Run the audit first:

   ```sh
   python "<skill>/scripts/version_sweep.py" audit "<folder>" --out "<report-dir>"
   ```

   Exit codes: `0` no old versions/duplicates found, `1` at least one finding, `2` invalid input.
3. Review the report's version groups, duplicate sets, findings, and archive plan. Check the recommended keep choice: VersionSweep prefers a canonical name (no version token), then newest mtime, then the shorter path. A canonical older file can therefore be kept over a newer `_backup` file; override the plan if the user knows the newer copy is authoritative.
4. Run the dry-run archive and show the plan:

   ```sh
   python "<skill>/scripts/version_sweep.py" archive "<folder>" --target "<archive-dir>"
   ```

   Nothing is moved without `--apply`.
5. Only after user confirmation, run the same command with `--apply`. Files are moved (never deleted) to the archive directory preserving relative paths, and `manifest.json` records original path, archived path, SHA-256, size, and reason. Resolve name collisions with `.1`, `.2`, etc.
6. Do not archive files based only on an ambiguous name. Do not delete anything, do not touch `.git` history, and do not rewrite files. Report counts, findings with paths, the keep/archive decision, the manifest path, and what was not checked (semantic content differences, version control history).

See [the rules reference](references/rules.md).
