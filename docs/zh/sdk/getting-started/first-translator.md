# 第一个翻译器

这一页翻译字幕：先逐行翻译，再加上你自己的要求和一点上下文。

把下面五条字幕存成 `sample.srt`。每条由序号、时间轴和文字组成，条与条之间空一行：

```text
1
00:00:01,000 --> 00:00:03,000
Did you read <i>The Lighthouse</i>?

2
00:00:03,500 --> 00:00:05,000
Twice. My sister wrote it.

3
00:00:06,000 --> 00:00:08,500
<i>Then you know how it ends.</i>

4
00:00:09,000 --> 00:00:11,000
I know how she says it ends.

5
00:00:12,000 --> 00:00:14,000
That is not the same thing.
```

## 逐行翻译

把这个程序存成 `first.py`：

```python
# first.py
from pathlib import Path

import wenyi_core as wy

# Read the subtitles.
subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

# Translate them one by one.
engine = wy.Engine("deepseek", "en", "zh")
targets = []
for unit in units:
    targets += engine.translate([unit])

# Write the translated subtitles.
blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("first.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

```bash
uv run first.py
```

它会写出 `first.srt`。任何翻译程序都由这三部分组成：

1. **读取。** 文件里的每一块变成一个单元。`wy.Unit` 的第一个参数是要翻译的文字，
   第二个归你自己用，这里放的是序号和时间轴。它们从不发给模型，自然不会被改坏。
2. **翻译。** `wy.Engine` 需要模型和两种语言。它的 `translate` 方法接收一个单元列表，返回译文列表，每个单元一份，顺序相同。
   这里两边都只有一项。
3. **写出。** 从 `unit.meta` 取回序号和时间轴，原来文字的位置换成译文。

引擎会检查每次回答。如果模型把两段合并了，或者漏了一段，引擎会重新询问；
始终得不到可用结果时报错 `TranslationError`，而不会把别行的文字还给你。

这个版本有个弱点：每一行都是单独翻译的。第二条字幕是
“Twice. My sister wrote it.”，模型根本不知道 it 指什么。

<a id="context"></a>

## 加上要求和上下文

`context.py` 多告诉模型两件事：你的要求，以及刚才说过的话。只有中间部分不一样：

```python
# context.py
from pathlib import Path

import wenyi_core as wy

INSTRUCTIONS = """
These are film subtitles.
Keep every line short enough to read in two seconds.
Use natural spoken language and keep each speaker's tone.
"""

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine(
    "deepseek", "en", "zh", prompts={"translate": INSTRUCTIONS}
)
targets = []
for unit in units:
    recent = "\n".join(str(target) for target in targets[-3:])
    targets += engine.translate([unit], context=recent)

blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("context.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

给 `translate` 的提示词会追加到文译内置的提示词后面。`context` 可以是任何文字，模型只会参考，
不会翻译它。这里放的是最近三条译文，换成剧情梗概，或者“现在是谁在说话”的说明，也完全可以。

两处都改一改，比较结果。上下文越多，语气和人称越稳定，每次请求也会贵一点。
能告诉模型的全部内容，见手册里的[提示词与上下文](../manual/prompts.md)。

下一步：[保存进度](save-progress.md)，并且一次发送好几行。
