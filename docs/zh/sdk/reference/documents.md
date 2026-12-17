# 读写文件

`engine.open` 和 `project.write` 使用的就是这两个函数。想查看文档里的单元，或者不用项目时，
可以直接调用它们。

## read

```python
wy.read(path, cache=None, pdf=None)  # -> list[Unit]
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
    pdf=None,
)
```

把译文写入原文件的副本。输出格式由目标文件的扩展名决定：`.epub`、`.docx`、`.html`、`.htm`、
`.md`、`.markdown` 或 `.txt`，不必与原文件相同。通过 [bridge](#pdf) 读取的 PDF 还可以写成 `.pdf`。

| 参数 | 含义 |
|---|---|
| `units` | 译好的单元。可以缺少单元或没有译文，这些地方保留原文。 |
| `original` | 当初读取的同一个文件，未经修改 |
| `target`、`source` | 语言。只有双语输出需要 `source`。 |
| `bilingual`、`source_first` | 同时写出原文和译文，译文在前或原文在前 |
| `cache`、`pdf` | 只用于 [PDF](#pdf)，与 `read` 中的值相同 |

仍在 `unresolved` 里的项目按格式自身的规则处理：注释移到段末，样式按比例估算位置或放弃，
公式和图片则省略，并记录警告。各种格式能保留什么，见[格式参考](../../reference/formats.md)。

<a id="pdf"></a>

## PDF

PDF 要由一个服务来读取。这需要等待一段时间，所以结果会保存在一个目录里，同一个文件下次直接使用。
`engine.open("book.wenyi", "book.pdf")` 把它命名为 `book.wenyi.files`。直接使用 `read` 和 `write` 时，
两个调用都要指定同一个 `cache` 目录：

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

像这样不写 `pdf=` 时，由 MinerU 服务把 PDF 转换成 EPUB。这需要 `MINERU_API_KEY`，并会把文件发送给该服务。
原来的页面不会保留，所以不能再写成 PDF。

写了 `pdf=` 时，由 bridge 读取。两者的区别和启动方法见 [PDF 文件](../manual/pdf.md)：

```python
wy.PdfBridge(url="http://127.0.0.1:8765", pages=None, timeout=600.0)
```

| 参数 | 含义 |
|---|---|
| `url` | 正在运行的 `wenyi-babeldoc-bridge` 的地址 |
| `pages` | 只处理这些页，从 1 开始数：`"1-20,25"` |
| `timeout` | 读取或写出 PDF 最多用多少秒 |

把它作为 `pdf=` 传给 `engine.open`，或者同时传给 `read` 和 `write`。对其他格式没有影响。
这种 PDF 的单元多了两项信息：`meta` 里有从 1 开始数的 `page`；既不是标题也不是段落的文字，
`role` 是[它在页面上的类型](../manual/pdf.md#units)。

每个文件和每种 `pages` 只向 bridge 请求读取一次，写出 PDF 时再请求一次。如果 bridge 记住的版面已经不能用，
`write` 会让它重新读取。如果这时文字的划分变了，`write` 会报错，下一次 `read` 或 `engine.open` 则返回新的单元。

## book_title

```python
wy.book_title(path)  # -> str
```

不读章节，直接给出书名。EPUB 和 FB2 文件把书名写在元数据里；没写书名的 EPUB 和其他格式都用文件名。
[内置流程](workflow.md)按这个书名给每本书的进度目录命名，所以文件改名后仍能找到原来的进度。
