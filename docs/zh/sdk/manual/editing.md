# 不调用模型，直接编辑内容

运行和监管普通翻译任务用 CLI。需要自己决定选哪些位置、怎样修改时用 SDK。
编辑器面对的是有序的 `Unit`，不依赖文件格式。先试一个纯内存的例子：

```python
import wenyi_core as wy

units = [wy.Unit("Dämon und Teufel", target="魔鬼与魔鬼"), wy.Unit("Teufel")]
editor = wy.Editor(units)
hits = list(editor.search("魔鬼", side="target"))
for hit in hits:
    print(hit.unit.text, hit.before, hit.text, hit.after)

edits = editor.edit()
edits.replace(hits[0], "恶魔")
print(edits.preview())
updated = edits.apply()
assert str(updated[0].target) == "恶魔与魔鬼"
assert updated[1].target is None
assert str(units[0].target) == "魔鬼与魔鬼"
```

也可传入 `wy.read(path)` 或 `project.units()`。先看语境，再决定修改哪些位置。
`editor.concordance(source="Dämon", target_not="恶魔")` 查的是单元，不能证明逐词对应。
自定义筛选和统计直接用 Python。`apply()` 只返回新列表，不写文件或项目。
[write](../reference/documents.md) 要求原文不变，负责回填**译文**，不是源文件编辑器。

## 修改独立 EPUB 中的一处文字

翻译时，同名的正文标题和目录标签可以共用译文；EPUB 编辑视图则保留各自独立的位置。
以下示例假设 `book.epub` 有个名叫“One”的正文标题，刻意只改这一处。

```python
import wenyi_core as wy

book = wy.Epub.open("book.epub")
editor = book.editor()
hit = next(h for h in editor.search("One") if h.unit.role == "title")
changes = editor.edit()
changes.replace(hit, "Opening")
plan = book.edit(changes)
print(plan.preview()["changes"])
revised = plan.commit("Rename the body heading")
output = revised.export("repaired.epub")
assert revised.verify(output)["verified"]
```

需要跨进程保留历史时传 `state_dir="private-edits"`，之后用同一原始输入和目录重新打开。
调整结构前先核对 `book.spine`、`book.navigation`、`book.issues` 和实际链接落点。
改阅读器目录用 `plan.toc`，不要对链接地址做文本替换。新的源文件需要匹配的新项目状态。
这个适配器不意味着其他格式也支持无损改写原文件。

**原书的正文和注文默认不动**。目录、标题、链接和书名等信息可以修，但 `book.edit(changes)`
会拒绝修改正文。只有确实要修订正文时才传 `allow_body=True`，例如手头只有一本译好的 EPUB。

## 校改已保存的译文

使用已初始化的**本地 CLI 项目**，工作目录、原始输入和配置与翻译时一致。
以下示例假设 `story.txt` 含有“Alice left.”，且术语表里还没有 Alice。
译文和术语在同一私有版本中修改。

```python
import wenyi_core as wy

book = wy.BookWorkspace.create("story.txt", name="Names", config="config.yaml")
editor = book.editor()
unit = next(editor.search("Alice left.")).unit
changes = editor.edit()
changes.update(unit, target="爱丽丝走了。")
plan = book.edit(changes)
plan.glossary.add("Alice", "爱丽丝", type="person")
print(plan.preview()["changes"])
revised = plan.commit("Check Alice")
print(revised.id, revised.revision, revised.export("preview.txt"))
```

这里的内容只允许改译文。改术语不会自动改正文。文本中的 `￼`（U+FFFC）代表图片、公式或脚注，
用 `update` 重写整段时，在译文的相应位置按顺序各写一个。它代表什么，看 `unit.text.placeholders`
中对应项的 `hint`，脚注的 `hint` 就是注文。日文词后面的 `〘たかなし〙` 是印在字上方的读音，
检索时会跳过，不要写进译文。`revised.publish()` 预览写回正式项目的提案，
不是保存私有版本。单独确认实际修改后才能传入 `confirm`。恢复、冲突和中断处理见
[编辑与版本](../reference/editing.md)。
