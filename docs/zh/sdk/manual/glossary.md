# 术语表

长文里同一个名字每次都要译得一样，术语表就是这些决定的清单。最简单的术语表是一个字典：

```python
names = {"The Lighthouse": "《灯塔》"}
targets = engine.translate(batch, glossary=names)
```

每个项目还有自己的术语表 `project.glossary`。翻译、润色或审校一个批次时，
引擎会使用其中出现在本批的术语。

如果想让模型来建，就得决定什么时候建。下面两个程序演示了两种主张。
它们翻译一个文本文件，随便找一篇英文故事存成 `story.txt` 即可。

## 先通读，再翻译

这件事没有现成的方法，所以程序自己写了提示词：

```python
# terms_first.py
import wenyi_core as wy

PROMPT = """List the names of people, places and works in this English text.
Give each one a Chinese translation that fits all of its uses.
Return JSON: {"names": [{"source": "...", "target": "..."}]}

"""

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("terms_first.wenyi", "story.txt")

# Read everything and agree on the names.
# The glossary is saved, so this happens once.
if len(project.glossary) == 0:
    text = "\n".join(str(unit.text) for unit in project.units())
    answer = engine.ask_json(PROMPT + text, label="my.names")
    for name in answer["names"]:
        project.glossary.add(name["source"], name["target"])

# Then translate.
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

project.write("terms_first.txt")
```

`engine.ask_json` 发送提示词，并返回解析好的回答。

## 从刚译完的内容里学

`engine.extract_terms` 对照原文和译文，返回其中实际使用的术语：

```python
# terms_along.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("terms_along.wenyi", "story.txt")

for batch in project.pending("translate"):
    batch.save(engine.translate(batch))
    # Learn names from what was just translated.
    for term in engine.extract_terms(batch):
        project.glossary.add(term)

project.write("terms_along.txt")
```

<a id="which-one"></a>

## 怎么选

| | 译前建 | 边译边建 |
|---|---|---|
| 第一批 | 已经使用定好的译名 | 还没有术语 |
| 译法 | 没有看过成句的译文就定下来 | 来自结合上下文译出的句子 |
| 费用 | 对全文请求一次，长文需要自己拆分 | 每批多一次请求 |
| 修改 | 付费翻译之前就能先改好清单 | 只影响后面的批次，前面的需要 `redo` |

两种可以一起用，也可以跳过某些批次，或者每章提取一次，循环是你的。
有些术语要看完整章才清楚：

```python
glossary = project.glossary
chapter = []
for unit in project.units("translate"):
    if unit.group == "chapter 0":
        chapter.append(unit)
for term in engine.extract_terms(chapter, known=glossary):
    glossary.add(term)
```

## 以谁为准

`glossary.add` 会保留已有译法，`glossary.set` 则会覆盖。以第一次为准还是以最近一次为准，由你决定，
也可以交给人来判断：

```python
for term in engine.extract_terms(batch):
    known = glossary.get(term.source)
    if known is not None and known.target != term.target:
        print(f"{term.source}: {known.target} or {term.target}?")
    glossary.add(term)
```

`extract_terms` 的译法取自你传入的单元。想以作品中首次出现处为准，就把前面的单元作为 `history=` 传入。
