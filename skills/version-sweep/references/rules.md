# VersionSweep rules

Static filename and SHA-256 analysis. No file content is rewritten and nothing is
deleted. Archiving is dry-run unless `--apply` is passed.

## Version filename patterns

A filename is treated as a version/backup copy when its stem ends with one or more
tokens (case-insensitive, separated by `_`, `-`, `.`, or a space):

`v1`, `v1.2`, `old`, `backup`, `bak`, `copy`, `final`, `new`, `tmp`, `orig`, `draft`,
`修订`, `修改`, `最终`, `终稿`, `备份`, `副本`, `版本N`, `第N版`, `(1)`.

Also recognized: `.bak`, `.tmp`, `.orig` suffixes and a trailing `~`.

Tokens are stripped repeatedly to obtain the base name. Files are grouped only within
the same directory and extension, so `a/data.csv` and `b/data.csv` are not treated as
versions of each other (they are compared by content hash instead).

## Keep rule

Within a group, the recommended keep file is chosen by:

1. canonical name (no version token) beats any versioned name;
2. newest modification time;
3. shorter relative path;
4. lexicographic path (deterministic tie-break).

Because canonical wins first, `notes.txt` is kept over a newer `notes_backup.txt`.
For version-only groups such as `paper_v1/v2/final`, the newest mtime wins.

## Findings and archive plan

| Code | Meaning |
|---|---|
| `OLD_VERSION` | non-keep file in a group with more than one version |
| `BACKUP_FILE` | single file with a version/backup token and no other version found (review only, not in the archive plan) |
| `DUPLICATE_CONTENT` | file has identical SHA-256 to another file (non-empty files only); the non-keep copy is in the archive plan |

Empty files are not considered duplicates (to avoid noise from placeholder files).
`.git`, `node_modules`, `__pycache__`, `.venv`, `venv`, `.idea`, and `.vscode` are
skipped; symlinks are skipped.

## Archive behavior

- Default is dry-run: prints `DRY-RUN path -> destination` and changes nothing.
- `--apply` moves files with `shutil.move` into `<target>/<relative path>`, creating
  parent directories. Existing destination names get `.1`, `.2`, ... suffixes.
- `manifest.json` in the target records `archived_at`, `source`, and `moves` entries
  (`path`, `archived_to`, `sha256`, `size`, `reason`); repeated runs append moves.
- A target directory inside the source is excluded from scanning.

## Limitations

- Similar-but-not-identical versions are not diffed; only filename grouping and exact
  hash duplicates are detected.
- A version token does not prove a file is obsolete; always confirm the keep choice.
- No git history or cloud/trash integration; files are moved, not deleted.
- Reports contain file names and hashes; keep private reports local.
