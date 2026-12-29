# PDF 文件

PDF 只记录每个字印在哪里，并不记录哪些行属于同一段，所以要先由另一个程序把文字找出来。
有两种办法，结果也不同：

| | bridge | MinerU |
|---|---|---|
| 得到什么 | 页面不变，文字换成译文：分栏、插图和公式都留在原处 | 没有固定页面的书，例如 EPUB |
| 扫描件 | 不行，PDF 里必须有文字 | 可以识别 |
| 在哪里运行 | 你的电脑 | 在线服务，会收到你的文件 |
| 需要什么 | 先启动它 | `MINERU_API_KEY` |
| 程序里怎么写 | `pdf=wy.PdfBridge()` | 不用写，这是默认方式 |

本页介绍 bridge。MinerU 不需要更多说明，见[参考](../reference/documents.md#pdf)。

## 启动 bridge

bridge 是一个独立的程序，叫做 `wenyi-babeldoc-bridge`。另开一个终端，在那里启动它，并让它一直运行：

```bash
export WENYI_BABELDOC_STATE_DIR="$HOME/wenyi-bridge"
uvx --python 3.12 wenyi-babeldoc-bridge
```

第一次启动要下载程序，需要等一会儿。处理第一个 PDF 也会更久，因为还要下载字体，以及识别页面各部分的模型。
显示地址 `http://127.0.0.1:8765` 时，bridge 就准备好了。

第一行指定 bridge [保存版面](#layout)的目录。在 Windows 上请写成
`$env:WENYI_BABELDOC_STATE_DIR = "$HOME\wenyi-bridge"`。其他安装方法见
[它自己的文档](https://github.com/BigDawnGhost/wenyi-babeldoc-bridge/blob/main/docs/zh/installation.md)。

> [!NOTE]
> bridge 包含 BabelDOC，许可证是 AGPL-3.0，与文译不同。你的程序只是向它发送请求。
> 不要导入它；要提供给别人使用之前，请先阅读它的许可证。

## 翻译一篇论文

把下面的内容保存为 `pdf.py`，与 `paper.pdf` 放在一起：

```python
# pdf.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh", genre="academic")
bridge = wy.PdfBridge(pages="1-2")
project = engine.open("paper.wenyi", "paper.pdf", pdf=bridge)

for batch in project.pending("translate"):
    targets = engine.translate(batch)
    for term in engine.extract_terms(batch, targets):
        project.glossary.add(term)
    batch.save(targets)

project.write("paper.zh.pdf")
project.write("paper.both.pdf", bilingual=True)
```

与[翻译一本书](../getting-started/first-book.md)相比，有三处不同：

- `pdf=bridge` 让 bridge 读取文件。程序会等它读完，很长的书需要几分钟。
- `pages="1-2"` 把全部工作限制在两页以内，足够判断效果。删掉它再运行，就会翻译其余部分，
  已经译好的页会保留。也可以写成 `"1-20,25"` 或 `"7-"`。
- 文件名以 `.pdf` 结尾时，写出的是原来的页面，文字换成译文。`bilingual=True` 把同一页的两种版本并排放置。

其他扩展名同样可用。`project.write("paper.zh.docx")` 把同一份译文写成没有固定页面的文档，这时不需要 bridge。

<a id="units"></a>

## 选择要翻译的内容

来自 bridge 的单元带有更多信息。`unit.meta["page"]` 是页码，从 1 开始数。`unit.role` 说明这段文字在页面上是什么：

| `role` | 文字 |
|---|---|
| `"body"`、`"title"` | 段落和标题 |
| `"figure_caption"`、`"table_caption"`、`"table_footnote"`、`"formula_caption"` | 属于插图、表格或公式的文字 |
| `"abandon"` | 页眉、页脚之类 |
| 其他名称，例如 `"fallback_line"` 或 `"unknown"` | bridge 无法归类的文字 |

这些都会翻译，但只有段落和标题会用作上下文，所以夹在句子中间的图表说明不会造成干扰。
不想翻译的部分用 `select` 排除：

```python
def wanted(unit):
    return unit.meta["page"] < 30 and unit.role != "abandon"


project = engine.open("paper.wenyi", "paper.pdf", pdf=bridge, select=wanted)
```

章节来自 PDF 的书签，所以 `unit.meta["chapter_title"]` 的用法和书一样。没有书签的 PDF 整个算作一章。

## 链接和斜体要多花请求

公式是占位符，会跟着句子走，由 bridge 照原样印出来。链接和样式不同的词则要在译文里找到对应位置。
引文和变量通常原样留在译文里，不花请求就能找到；译过的片段每处需要一次小请求。如果可以不要它们：

```python
for batch in project.pending("translate"):
    batch.save(engine.translate(batch, align=False))
```

这样，这些词的样子就和所在段落的其他文字相同，其中的链接也不能点击。

<a id="layout"></a>

## 什么保存在哪里

| 位置 | 内容 | 删除以后 |
|---|---|---|
| `paper.wenyi` | 你的译文 | 译文丢失 |
| `paper.wenyi.files` | bridge 从 PDF 里找到的内容 | bridge 重新读取 PDF |
| `WENYI_BABELDOC_STATE_DIR` | bridge 读过的每个 PDF 的精确版面 | 同上 |

所以，你花钱得到的东西都不依赖 bridge。如果它丢了版面，或者新版本无法使用旧的版面，
`project.write` 会让它重新读取 PDF，然后继续。不设置 `WENYI_BABELDOC_STATE_DIR` 时，
bridge 使用临时目录，电脑每次重启后都会这样重读一次。

新版本划分文字的方式可能不同。这时 `project.write` 会停下来，而不是去猜。请把整个程序再运行一次：
它会翻译变了的段落，其余的保留。

bridge 不会自己删除版面。PDF 都处理完以后，先停止它，再删除它的目录。

## 检查结果

打开新的 PDF，对照看几页。有些地方并不完美：

- 译文必须放进原文的位置，所以字可能印得小一些。
- 模型弄丢的公式会被省略，日志里有警告。句子的意思可能因此改变。
- 图片里的文字和书签保持原文。双语 PDF 没有书签。
- 画在页面上的线条（例如链接的下划线）留在原来的位置。

细节见[格式参考](../../reference/formats.md#babeldoc)。

## 出问题时

bridge 的错误是 `wenyi_core.formats.pdf_bridge.BabeldocBridgeError`。已完成的译文始终在项目里，
所以排除原因后再运行一次程序就行。

| 消息 | 怎么办 |
|---|---|
| `Cannot connect to BabelDOC bridge` | 启动它。如果它使用别的地址，请传入：`wy.PdfBridge("http://127.0.0.1:9000")`。bridge 没有密码，不要让互联网能够访问它。 |
| `only scanned images` | 去掉 `pdf=`，改用 MinerU；或者用 OCR 程序加上文字层。 |
| `extract request failed: timed out` | 读取这个 PDF 超过了十分钟。给更多秒数，例如 `wy.PdfBridge(timeout=3600)`，或者减少 `pages`。 |
| `could not typeset translation on page 7` | 有一段译文太长，放不下。[重做这一页](projects.md#redo)，并在提示词里要求句子简短。 |
| `divides its text differently` | 把整个程序再运行一次，见[上文](#layout)。 |

## 在内置流程中使用

[`wy.BookWorkflow`](built-in-workflow.md) 也能使用 bridge，但用的是各个应用的设置，而不是 `wy.PdfBridge`：

```python
workflow = wy.BookWorkflow(
    engine,
    folder="paper-work",
    review=False,
    pdf_backend="babeldoc",
    babeldoc_pages="1-2",
)
workflow.run("paper.pdf", "paper.zh.pdf")
```

另外两项[设置](../../reference/configuration.md#流程设置)是 `babeldoc_bridge_url` 和 `babeldoc_timeout`。
这个流程不会让 bridge 再读一遍 PDF。全书完成之前，请保留 bridge 的目录。
