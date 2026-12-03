# 保存进度

还有两个问题。每条字幕都要带上一整份提示词，又慢又费钱；
而且如果翻到第 900 行（共 1000 行）时电脑睡眠了，前面的 900 行就全没了，
因为它们只存在于列表 `targets` 里。

项目同时解决这两点。它是一个文件，保存你的单元和所有已完成的译文。存成 `progress.py`：

```python
# progress.py
from pathlib import Path

import wenyi_core as wy

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("progress.wenyi", units)
for batch in project.pending("translate", tokens=400):
    batch.save(engine.translate(batch))

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("progress.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `engine.open("progress.wenyi", units)` 打开项目文件，没有就新建一个。
- `project.pending("translate")` 返回名为 `"translate"` 的步骤还没完成的单元，
  并按大约 400 token 原文分成批次。token 是单词的片段，400 token 大致相当于 300 个英文单词。
  步骤叫什么名字由你定。
- `engine.translate(batch)` 自己会加上上一页说的上下文：它去查这一批之前的译文。
  它还会给模型看下一条原文，一句话被分到两个批次时会有帮助。
- `batch.save(...)` 把整批写入磁盘，要么全部写入，要么什么都不写。
- `project.units()` 再次返回全部单元，这时带上了译文。`unit.output` 是译文，还没有译文时是原文。

把程序运行两次，第二次会立刻结束，一次请求也不发。翻译长文件时中途按 Ctrl+C，
下次会从最后保存的批次接着做。在 `sample.srt` 里添一条字幕，就只翻译这一条。

删掉 `progress.wenyi` 就等于删掉已保存的译文。养成两个习惯可以少踩坑：

- 每种目标语言用一个单独的项目文件。引擎会拒绝打开别的语言的文件。
- 每个程序用一个单独的项目文件。如果另一个程序也把步骤叫做 `"translate"`，
  它会在这个文件里发现已经没有事情可做。

## 重新翻译

**改了提示词或换了模型，不会自动重做任何内容。** 旧结果是花钱得到的，你也许想留着。
确实想重做时，明确说出来：

```python
import wenyi_core as wy

project = wy.Project("progress.wenyi")
project.redo("translate")
```

这样 `progress.py` 就会全部重新翻译。只想重做一部分，就写一个函数，对每个单元回答“是”或“否”，
再作为 `where` 传入：

```python
import wenyi_core as wy


def mentions_lighthouse(unit):
    return "Lighthouse" in str(unit.text)


project = wy.Project("progress.wenyi")
project.redo("translate", where=mentions_lighthouse)
```

下一步：[保留变量和斜体](rich-text.md)。
