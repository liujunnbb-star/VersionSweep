# VersionSweep · 旧版本与重复文件清理

`paper_v1`、`paper_old`、`paper_final` 到底哪个是当前版本？哪些重复文件可以归档？

VersionSweep 是一个智能体 Skill 加离线 Python 工具，用来找出文件夹里的旧版本、备份和内容完全重复的文件，推荐保留项，并把其余文件安全归档。它**不删除任何文件**；归档默认只做 dry-run，只有加 `--apply` 才会真正移动。

## 一分钟体验

在项目根目录用 Python 3.9 或更高版本执行，无需第三方依赖。

```sh
python skills/version-sweep/scripts/version_sweep.py scan demo/workspace
python skills/version-sweep/scripts/version_sweep.py audit demo/workspace --out demo/preview
python skills/version-sweep/scripts/version_sweep.py archive demo/workspace --target demo/archive
```

打开 `demo/preview/report.html`。合成示例故意包含多个版本的论文稿、一组“正式文件+备份”、一个中文命名的重复文件，以及一个单独的旧文件。检查结果为 **6 个 WARN**、3 个版本组、2 组重复内容、4 个待归档文件，退出码为 1。上面的 archive 命令是 dry-run，不会移动任何文件。

确认计划后，再加 `--apply` 真正移动；归档目录会生成 `manifest.json`。

## 检查内容

| 检查 | 示例 |
|---|---|
| 版本分组 | `paper_v1.md`、`paper_old.md`、`paper_final.md`；`notes.txt` + `notes_backup.txt`；中文 `修订/最终/副本` |
| 内容重复 | 跨文件/跨目录 SHA-256 完全相同 |
| 保留规则 | 无版本后缀的正式名优先，其次最新修改时间，再次较短路径 |
| 归档计划 | 默认 dry-run；`--apply` 移动文件、写 manifest、处理重名冲突 |

完整规则见 [规则说明](skills/version-sweep/references/rules.md)。

## 让智能体使用

把整个 `skills/version-sweep` 文件夹复制到智能体的 skill 目录（`$CODEX_HOME/skills`、`~/.codex/skills` 或 `.claude/skills`）。新开会话后试试：

> 用 $version-sweep 检查这个文件夹里的旧版本和重复文件，先给我看保留/归档计划，我确认前不要移动任何文件。

## 范围与限制

- 离线、只用 Python 标准库、不联网。
- 仅基于文件名与 SHA-256 的启发式判断；不会比较内容相似但不完全相同的版本。
- 不删除文件；只有 `--apply` 才移动；归档前请确认保留项。
- 报告包含文件名和哈希，私有目录请把报告留在本地。

## 许可证

MIT。示例数据全部为合成数据，不包含任何私有信息。
