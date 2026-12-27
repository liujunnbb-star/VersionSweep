# VersionSweep

**Which `paper_v1`, `paper_old`, `paper_final` is actually current, and which duplicates can go?**

VersionSweep is an agent skill and offline Python tool that finds old versions, backups, and exact duplicate files, recommends what to keep, and archives the rest safely. It never deletes files; archiving is a dry run unless you pass `--apply`.

## Try it locally

Run from the repository root with Python 3.9+. Only the standard library is required.

```sh
python skills/version-sweep/scripts/version_sweep.py scan demo/workspace
python skills/version-sweep/scripts/version_sweep.py audit demo/workspace --out demo/preview
python skills/version-sweep/scripts/version_sweep.py archive demo/workspace --target demo/archive
```

Open `demo/preview/report.html`. The synthetic workspace deliberately contains versioned papers, a canonical + backup notes pair, an exact duplicate under a Chinese filename, and a lone old file. The audit reports **6 WARN**, 3 version groups, 2 duplicate sets, and an archive plan of 4 files; it exits with code 1. The archive command above is a dry run and moves nothing.

To actually move the planned files, review the plan and rerun with `--apply`; a `manifest.json` is written to the archive directory.

## What it checks

| Check | Examples |
|---|---|
| Version groups | `paper_v1.md`, `paper_old.md`, `paper_final.md`; `notes.txt` + `notes_backup.txt`; Chinese `修订/最终/副本` |
| Exact duplicates | same SHA-256 content across files or directories |
| Keep rule | canonical name first, then newest mtime, then shorter path |
| Archive plan | dry-run by default; `--apply` moves files, writes manifest, handles name collisions |

See [the rules reference](skills/version-sweep/references/rules.md).

## Use with an agent

Copy the whole `skills/version-sweep` directory into the agent's skill directory (`$CODEX_HOME/skills`, `~/.codex/skills`, or `.claude/skills`). Start a new session and try:

> Use $version-sweep to audit this folder for old versions and duplicate files. Show me the keep/archive plan first; do not move anything until I confirm.

## Scope and limitations

- Offline, Python standard library only, no network.
- Filename + SHA-256 heuristics only; similar-but-not-identical versions are not diffed.
- Never deletes files; moves only with `--apply`; review the keep choice before archiving.
- Reports contain file names and hashes; keep private reports local.

## License

MIT. The demo is synthetic and contains no private data.
