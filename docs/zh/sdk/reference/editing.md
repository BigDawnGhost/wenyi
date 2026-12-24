# 编辑与版本

完整示例见[编辑内容](../manual/editing.md)。所有名称都来自 `import wenyi_core as wy`。
读取和编辑单元不需要模型。

## Editor

```python
wy.Editor(units)
editor.search(query, side="source", pattern=False, ignore_case=False, normalize=False)
editor.context(unit, before=1, after=1)
editor.concordance(source="", target="", target_not="")
editor.edit()
edits.replace(match, value)
edits.update(unit, target=...)
edits.preview()
edits.apply()
text.replace_range(start, end, value)
```

`editor.units` 是 `Unit` 元组。`search` 逐个返回 `Match`，带有 `unit`、`index`、`side`、
`start`、`end`、`text`、`before` 和 `after`。默认按字面查询，`pattern=True` 启用正则。
`normalize=True` 在 NFKC 文本上查找，偏移仍对应原始 `RichText.text`。
读音（`text.readings` 为真时的 `〘…〙`）不会打断词语：查询可以跨过它，也可以单独命中读音；
查询中含有 `〘` 时，按存储的原样查找。正则表达式按原样执行。
匹配不能为空。`context` 包含指定的单元或下标。`concordance` 返回同时满足所有字面条件的单元，
待译单元不匹配任何译文条件。

`edit()` 返回 `Edits`。`replace` 接收本编辑器的命中对象和字面替换文字。`update` 按单元或
下标设置完整译文，原文中每个占位对象用一个 `￼`（U+FFFC，即 `wy.OBJECT_CHAR`）表示，
顺序与原文一致（重写已有译文时与原译文一致）。图片和公式不能省略，脚注可以省略，省略后位置待定。`preview` 校验并返回 `TextChange` 记录（`index`、`side`、`start`、
`end`、`expected`、`value`）；`apply` 返回新单元，原单元不变。偏移为半开区间。
重叠、替换占位符、区间边界无法确定、把读音抄进译文时会报错，一次列出所有出错的单元。`RichText.replace_range` 对单个区间使用同样的规则。
不要把改动过原文的单元传入 `wy.write`。

## Epub

```python
wy.Epub.open(path, state_dir=None)
epub.editor()
epub.nodes(resource)
epub.edit(changes=None, allow_body=False)
wy.TocEntry(title, destination, fragment="", children=())
epub.verify(against=None)
wy.Epub.compare(before, after)
epub.export(output)
```

`state_dir=None` 只保留临时历史。要在以后继续，请选定一个私有文件夹，下次与同一原书一起传入；
首次提交时才会创建它。版本 0 就是原书。`resources` 列出可以编辑的成员：先是包文档（OPF），
然后是目录文件和各页面。`links` 和 `issues` 提供事实，不判断落点是否符合编辑意图。

`spine` 中每页提供 `href`、`title`、`units`、`headings`、`anchors`、`incoming` 和 `outgoing`。
`incoming` 包含 OPF 中的清单条目，所以没有其他链接指向的页面也有一条。`navigation` 包含所有目录的
条目，`toc` 按前序列出第一棵非空目录。每个条目带有 `id`、`title`、`kind`（`nav` 或 `ncx`）、
`depth`、`parent_index`、`destination`、`fragment` 和 `page`；落点不在 spine 中时 `page` 为 `None`。

编辑器把不同位置的相同文字分开保留，不模拟 CSS 渲染：

| `role` | 文字 | 能否修改 |
| --- | --- | --- |
| `title` | 页面内的 `h1` 到 `h6` 标题 | 能 |
| `navigation` | 目录、地标和页码表的标签 | 能 |
| `page-title` | 页面的 `<title>`。Wenyi 分章和给章节命名时都不用它。 | 能 |
| `metadata` | 书名、人名、简介、主题、出版社和版权信息 | 能 |
| `body`、`note` | 正文；标明为脚注或尾注的内容 | 需要 `allow_body=True` |

读音、脚注和对象的写法与 [`read`](documents.md) 一致：占位符的 `hint` 是注文，或对象的原始标记，
`data["kind"]` 说明是哪一种。`wy.read(path)` 还能看到 Wenyi 会翻译的章节及其全文：
每个单元的 `meta` 写有所属章节。

将当前视图的原文侧 `Edits` 传给 `edit`。受保护的文字，以及不属于任何单元的文字，
没有 `allow_body=True` 时拒绝修改；计划会记录这一选择。

| 修改目录 | 作用 |
| --- | --- |
| `plan.toc.insert(title, destination, parent=None, index=None)` | 在同级条目中从零计数的位置插入，省略位置时放在末尾 |
| `plan.toc.update(entry, title=..., destination=...)` | 修改标签或落点 |
| `plan.toc.move(entry, parent=..., index=None)` | 连同子条目一起移动，`parent=None` 表示顶层 |
| `plan.toc.remove(entry, subtree=False)` | 删除条目，不会删除正文；有子条目时需要 `subtree=True` |
| `plan.toc.replace(entries)` | 用嵌套的 `TocEntry` 替换**整棵**目录 |

目标可以是页面、自带锚点的单元，或解码后的容器路径加可选的 `fragment`（不带 `#`）。
每次修改都会写入所有目录文件。除 `replace` 外，各目录的层级和目标必须一致。只有 `replace`
能新建缺失的目录，但它不保留标签内的标记。

`plan.set_field(resource, node, field, expected=..., value=...)` 修改同一视图的 `nodes(resource)`
列出的一处 `text`、`tail`、`href` 或 `src`。链接相对于该资源，而且必须指向 EPUB 内的文件。
OPF 和目录文件的字段修改不能与 `plan.toc` 放在同一版本。

**不支持：** 增加、删除、重排、拆分或合并页面，清空文字，以及修改其他属性、样式或脚本。
清单条目只有在文件缺失时才能改指向，否则原来的页面会从书中消失。

`plan.preview()` 返回 `changes`、`operations`、与 `issues` 格式相同的 `remaining_issues`，
以及 Wenyi 对结果的分章 `chapters`（`index`、`title`、`href`）。修改目录时，
`navigation_before` 和 `navigation` 用上面的字段列出全部条目，其中 `page` 是路径。
`verify` 将临时生成或指定文件的全部解压成员与此版本比对，并重新解析。它返回 `verified`、
`unexpected_members`、`remaining_issues`、`chapter_count`、`revision` 和 `source_sha256`。

## BookWorkspace

```python
wy.BookWorkspace.create(source, name=..., config="config.yaml")
wy.BookWorkspace.open(source, workspace_id, config="config.yaml", revision=None)
wy.BookWorkspace.list_workspaces(source, config="config.yaml")
workspace.editor()
workspace.edit(changes=None)
workspace.fork(name)
workspace.discard()
workspace.export(output, mono=True, bilingual=False)
workspace.run(stage, allow_model=False, chapter=None, until_chapter=None, autofix=False)
workspace.runs()
workspace.report()
workspace.publish(only=None, confirm=None)
workspace.publications()
workspace.undo(publication_id, confirm=None)
wy.BookWorkspace.recover(source, config="config.yaml")
```

面向本地 CLI 项目，不是 `wy.Project`、Web 或 Desktop。用 `id` 和 `revision` 继续工作。
`list_workspaces` 为每个副本返回一个字典，包含 `id`、`name`、`revision`（最新版本）、`created_at`
和 `discarded`。
`editor()` 把分成几片翻译的长段落显示为一个单元，修改方式与普通段落相同：计划按完整的句子
把新译文分配给各片，并写明每片的文字。只能提交译文侧的修改。`title_groups` 提供已保存的链接和落点。
`glossary` 是独立的 `Glossary` 副本。修改工作副本里的术语用 `plan.glossary.add(source, target, **fields)`、
`update(source, **fields)` 和 `delete(source)`；项目的术语库，也就是 `wenyi glossary list` 显示的内容，
要到 `publish` 才会改变。`update` 只改传入的字段，`aliases` 会替换整个列表。
`review` 为 `None` 或带 `summary`、`issues`、
`unresolved` 的快照。逐项核对 `unit`、`reasons`、`snapshot_target` 和 `current_target`。
`plan.resolve(issue, decision=..., reason=...)` 记录 `accepted`、`dismissed` 或 `deferred`，
不自动改译文。`plan.decide(topic, decision, reason=..., exceptions=(), evidence=())`
用位置 ID 记录依据。`decisions` 留在工作副本内，不进入模型提示词或正式项目。

`run` 须显式传入 `allow_model=True` 才运行 `translate` 或全书 `review`，只有审校可以请求
Autofix。用相同的输入、版本、设置和参数再次调用，会接着中断的那次继续。`runs` 包含中断尝试；`report` 读取流程版本或版本零保存的原审校结果。
`publish` 和 `undo` 默认只预览。得到明确批准后，保持选择不变，把返回的 `approval` 作为
`confirm` 再次调用。遇到冲突不要自动换新确认值重试。
同一工作副本可以反复发布，只有在上次发布之后被别人改过的位置才会冲突。`only` 中已发布的位置
会被跳过；指定长段落中的一片时，同段其他有改动的片会一起发布。分叉也会发布从原副本继承的未发布修改，
因此其预览可能多于 `diff()`。`recover` 只完成中断前已批准的发布。

## 共用的版本操作

两种适配器都接受自身编辑器生成的 `Edits`。在 EPUB 原书中，跨标记的修改须等长，不能修改合成的换行。
`plan.preview()["changes"]` 的每行都有 `id`、`before` 和 `after`。增删或移动目录项时，
整份目录合为一行。工作副本预览的 `warnings` 列出因修改而失去位置的脚注、链接和样式
（`position_not_preserved`）：脚注和链接会移到段尾，样式按比例估计或省略。没有修改的计划会报错。
先核对预览，再用 `plan.commit(summary)` 获得新的固定视图。
`plan.to_json()` 和 `book.load_plan(data)` 交换确定的操作，不保存查询。
`book.handoff()` 包含私人书籍内容，不是备份。`history()` 列出历史，`at(n)` 读取旧版本，
`diff()` 与版本零比较，`restore(n)` 追加恢复记录。导出不会覆盖文件：
`book.epub` 已存在时，结果写入 `book (1).epub`。以返回的路径或路径元组为准。
