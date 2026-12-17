# 项目

## Project

```python
wy.Project(path, units=None, steps=None, languages=None)
project.pending(step, tokens=1800, where=None)  # -> list[Batch]
project.units(step=None)  # -> list[Unit]
project.redo(step, where=None)  # -> int
project.write(destination, bilingual=False, source_first=False)
project.glossary  # -> Glossary
project.data  # -> MutableMapping[str, Any]
project.close()
```

把单元和结果存进一个 SQLite 文件。通常由 `engine.open` 创建；`wy.Project(path)` 不需要引擎就能打开
已有文件，用来查看内容或执行 `redo`。每次运行都传入重新提取的单元；不传 `units` 则按原样打开。
`close` 可以在程序结束之前释放文件，`with` 语句的效果相同。步骤怎样配合，见[项目与步骤](../manual/projects.md)。

| 成员 | 含义 |
|---|---|
| `languages=` | 以 `(原文语言, 译文语言)` 的形式记住。用别的语言打开这个文件会报错。 |
| `steps=` | 按顺序写明所有步骤。使用列表以外的名称会报错。以后可以插入步骤，但不能交换已有步骤的顺序。 |
| `pending(step, tokens=, where=)` | 这个步骤还没完成的单元，分成[批次](#batch)，每批约 `tokens` 的原文。`where` 用来排除单元。 |
| `units(step=None)` | 全部单元及其最新译文；指定 `step` 时，返回该步骤刚完成时的状态。 |
| `redo(step, where=)` | 丢弃这个步骤及其后步骤的结果，让它们重新执行，返回涉及的单元数。不写 `where` 时，该步骤在顺序中的位置也一并取消。 |
| `write(destination)` | 写出译好的文档，不论是否完成。格式由扩展名决定，见[写出](documents.md#write)。只适用于 `engine.open` 读取的文档。 |
| `glossary` | 存在文件里的 [`Glossary`](glossary.md#glossary)，改动立即保存。 |
| `data` | 存放自定义 JSON 值的字典。赋值立即保存，读取得到的是副本。 |

结果与原文逐字对应：原文改了就重新变为待处理，改回去又能找到先前的译文。
重新保存某个步骤时，后面步骤针对旧文本得到的结果会被丢弃，并记录一条警告。
更换提示词、模型或 `tokens` 不会丢弃任何结果。

## Batch

```python
batch.targets  # -> list[RichText | None]
batch.positions  # -> tuple[int, ...]
batch.terms()  # -> list[Term]
batch.recent(
    tokens=600, roles=("body", "title"), across_groups=None
)  # -> str
batch.following(roles=("body", "title"), across_groups=None)  # -> str
batch.save(targets)
batch.saved()  # -> tuple[Unit, ...]
batch.current()  # -> tuple[Unit, ...]
```

同一组里连续的几个单元。遍历它会得到其中的单元，所以批次可以直接传给引擎的方法。

| 成员 | 含义 |
|---|---|
| `units` | 本批的单元，`target` 是前面步骤的结果。 |
| `targets` | 只取这些结果。 |
| `positions` | 这些单元在 `project.units()` 中的位置。 |
| `terms()` | 项目术语表中出现在本批的术语。 |
| `recent(tokens=, roles=, across_groups=)` | 本批之前最近的译文，可直接用于 `context=`。取自同一组；如果项目里是文档，则取自前面的任何位置。`across_groups` 可以改变这一点。 |
| `following(roles=, across_groups=)` | 下一条原文，可直接用于 `following=`。取自同一组；如果项目里是文档，也会取下一章的开头，但下一章以标题开头时不取。`across_groups` 可以改变这一点。 |
| `save(targets)` | 为每个单元保存一个 `RichText` 或字符串，要么全部保存，要么都不保存。 |
| `saved()` | 同一批单元，`target` 换成本步骤的结果。没有保存过会报错。 |
| `current()` | 与 `saved()` 相同；保存之前则是 `units`。引擎使用的就是它。 |
