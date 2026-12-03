# 保存进度

还有两个问题。每条字幕都要带上一整份提示词，又慢又贵；而且译文只存在列表 `targets` 里，
翻到第 900 行时电脑睡眠，就全没了。

**项目**同时解决这两点。它是一个文件，保存你的单元和已完成的译文。存成 `progress.py`：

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
for batch in project.pending("translate", tokens=80):
    batch.save(engine.translate(batch))

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("progress.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `engine.open` 打开项目文件，没有就新建一个。
- `project.pending("translate")` 把还没翻译的单元分成批次。`"translate"` 是步骤的名字，由你来定。
- `tokens=80` 是每批原文的大致长度，token 是单词的片段。示例很短，调小才能分出三批。
  翻译真正的文件时去掉它，用默认的 1800。
- `engine.translate(batch)` 会自己带上这一批之前的译文，不用再写 `context`。
- `batch.save` 把整批写入磁盘，要么全部写入，要么什么都不写。
- `unit.output` 是译文，还没有译文时是原文。

把程序运行两次，第二次会立刻结束，一次请求也不发。中途按 Ctrl+C，下次会从最后保存的批次接着做。
在 `sample.srt` 里添一条字幕，就只翻译这一条。

每种目标语言、每个程序都用单独的项目文件。引擎会拒绝打开别的语言的文件；
另一个程序如果也把步骤叫做 `"translate"`，会发现已经没有事情可做。

## 重新翻译

**改了提示词或换了模型，不会自动重做任何内容**，因为旧结果也是花钱得到的。想重做时，明确说出来：

```python
import wenyi_core as wy

project = wy.Project("progress.wenyi")
project.redo("translate")
```

再运行 `progress.py`，就会全部重新翻译。下一页会演示怎样只重译其中几行。

下一步：[保持译名一致](consistent-names.md)。
