# 读写文件

`engine.open` 和 `project.write` 使用的就是这两个函数。想查看文档里的单元，或者不用项目时，
可以直接调用它们。

## read

```python
wy.read(path, cache=None)  # -> list[Unit]
```

从 EPUB、DOCX、HTML、FB2、PDF、Markdown 和纯文本文件中提取单元。

| 字段 | 值 |
|---|---|
| `group` | `"chapter 0"`、`"chapter 1"`，依此类推；正文标题里没有出现过的目录标题和书名排在最后，归入 `"titles"` |
| `role` | 标题为 `"title"`，脚注正文为 `"note"`，图片说明之类的文字为 `"attribute"`，其余为 `"body"` |
| `meta` | `{"chapter": 0, "chapter_title": "One", "segment": 3}`；`"titles"` 组里是 `{"title": ...}` |

注释、公式和图片会变成占位符，链接会变成区间，HTML 和 DOCX 的文字样式也是。
EPUB 里个别词的样式（例如一个斜体的词）在译文中会丢失。

## write

```python
wy.write(
    units,
    destination,
    original=...,
    target=...,
    source="auto",
    bilingual=False,
    source_first=False,
    cache=None,
)
```

把译文写入原文件的副本。输出格式由目标文件的扩展名决定：`.epub`、`.docx`、`.html`、`.htm`、
`.md`、`.markdown` 或 `.txt`，不必与原文件相同。

| 参数 | 含义 |
|---|---|
| `units` | 译好的单元。可以缺少单元或没有译文，这些地方保留原文。 |
| `original` | 当初读取的同一个文件，未经修改 |
| `target`、`source` | 语言。只有双语输出需要 `source`。 |
| `bilingual`、`source_first` | 同时写出原文和译文，译文在前或原文在前 |

仍在 `unresolved` 里的项目按格式自身的规则处理：注释移到段末，样式按比例估算位置或放弃，
公式和图片则省略，并记录警告。各种格式能保留什么，见[格式参考](../../reference/formats.md)。

<a id="pdf"></a>

## PDF

PDF 会先由 MinerU 服务转换成 EPUB。这需要 `MINERU_API_KEY`，会把文件发送给该服务，
也需要等待一段时间。`engine.open("book.wenyi", "book.pdf")` 把转换后的书保存在
`book.wenyi.files` 目录里。直接使用 `read` 和 `write` 时，两个调用都要指定同一个 `cache` 目录。
不能输出 PDF：

```python
units = wy.read("book.pdf", cache="book-cache")
wy.write(
    units,
    "book.zh.epub",
    original="book.pdf",
    target="zh",
    cache="book-cache",
)
```
