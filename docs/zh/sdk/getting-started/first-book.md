# 第一本书

EPUB 或 Word 文件的读写不用自己写。把文档的名字交给 `engine.open`，它会读取；
`project.write` 把译文写进这本书的副本。支持 EPUB、DOCX、HTML、FB2、Markdown 和纯文本，
PDF 也可以读取。

把下面的程序存成 `book.py`，旁边放一本名为 `book.epub` 的书：

```python
# book.py
import wenyi_core as wy

SKIPPED = ["Copyright", "References", "Index"]


def wanted(unit):
    return unit.meta["chapter_title"] not in SKIPPED


engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("book.wenyi", "book.epub", select=wanted)

# Read the book once, so that the first page already knows the last one.
if not project.data.get("synopsis"):
    project.data["synopsis"] = engine.summarize(project)
synopsis = project.data["synopsis"]

# Translate it, and learn names on the way.
for batch in project.pending("translate"):
    batch.save(engine.translate(batch, synopsis=synopsis))
    for term in engine.extract_terms(batch):
        project.glossary.add(term)

project.write("book.zh.epub")
```

```bash
uv run book.py
```

> [!WARNING]
> 一本书意味着几百次付费请求，请先按下面的方法试译一章。

## 新东西有哪些

- **跳过某些章节。** `select` 接受一个函数，对每个段落回答“是”或“否”。
  `unit.meta["chapter_title"]` 是段落所在章的标题。没有选中的内容，在新书里保持原文。
- **全书概要。** 人会先把书读一遍再动笔，程序也可以。`engine.summarize` 先概括每一章，
  再把各章的摘要合成概要，放进每次请求。`project.data` 是保存在项目文件里的字典，所以通读只做一次。
- **人名。** `engine.extract_terms` 从刚译完的批次里找出人名和固定说法，存进 `project.glossary`，
  之后的每次请求都会被告知要沿用这些译法。

## 先试译一章

在翻译循环的上方加上这个函数：

```python
def one_chapter(unit):
    return unit.group == "chapter 3"
```

再把 `project.pending("translate")` 改成 `project.pending("translate", where=one_chapter)`。
章从 0 开始数，最前面的几章往往只是封面和扉页。书的其余部分保持原文；
去掉 `where` 再运行，就会接着翻译。注意写概要时总是通读全书。

## 需要留意

- 模型的回答不可用时，`summarize` 返回空文字。程序会在没有概要的情况下继续翻译，下次运行再重新要一份。
- 每个链接、注释和样式不同的片段都需要一次小的对齐请求，教材里这类内容很多。
- PDF 会先由外部服务转换，见[读写文件](../reference/documents.md#pdf)。

## 接下来看什么

SDK 的各个部分你都见过了。之后需要什么就看什么：

| 我想 | 页面 |
|---|---|
| 换一个模型，或者用几个模型 | [选择模型](../manual/models.md) |
| 翻译自己的格式 | [编写格式](../manual/formats.md) |
| 改变告诉模型的内容 | [提示词与上下文](../manual/prompts.md) |
| 让译名保持一致 | [术语表](../manual/glossary.md) |
| 改进并检查译文 | [润色、审校与修订](../manual/review.md) |
| 对同一份文本执行多个步骤 | [项目与步骤](../manual/projects.md) |
| 翻得更快 | [同时翻译几个批次](../manual/concurrency.md) |
| 翻译书籍时使用官方流程 | [改造内置流程](../manual/built-in-workflow.md) |
