# 第一个翻译器

这一页翻译一小段电影字幕：先逐行翻译，看看会出什么问题，再解决它。

把下面的字幕存成 `sample.srt`。每条由序号、时间轴和文字组成，条与条之间空一行：

<details>
<summary>展开 24 条字幕</summary>

```text
1
00:00:01,000 --> 00:00:03,000
Did you read <i>The Lighthouse</i>?

2
00:00:03,500 --> 00:00:05,500
Twice. My sister wrote it.

3
00:00:06,000 --> 00:00:08,000
Ines Hale is your sister?

4
00:00:08,500 --> 00:00:11,000
She is. We grew up on Gull Rock.

5
00:00:12,000 --> 00:00:14,500
So the Keeper was a real person?

6
00:00:15,000 --> 00:00:17,500
Everyone on Gull Rock knew the Keeper.

7
00:00:18,000 --> 00:00:20,500
<i>He never spoke before the Long Tide.</i>

8
00:00:21,500 --> 00:00:23,000
You know it by heart.

9
00:00:23,500 --> 00:00:25,500
I know how Ines says it ends.

10
00:00:26,000 --> 00:00:28,000
That is not the same thing.

11
00:00:28,500 --> 00:00:30,000
No. It isn't.

12
00:00:31,000 --> 00:00:33,000
What happened to him, then?

13
00:00:33,500 --> 00:00:36,000
The Long Tide came a week early.

14
00:00:36,500 --> 00:00:38,500
It took the pier and two boats.

15
00:00:39,500 --> 00:00:41,000
And the Keeper?

16
00:00:41,500 --> 00:00:44,000
His lamp was still lit. He was gone.

17
00:00:44,500 --> 00:00:47,000
In the book, he rows away at dawn.

18
00:00:47,500 --> 00:00:50,000
Ines was nine. She needed him to row away.

19
00:00:51,000 --> 00:00:52,500
And what did you see?

20
00:00:53,000 --> 00:00:55,000
Ask me when we reach Gull Rock.

21
00:00:56,000 --> 00:00:58,000
Is anyone still living there?

22
00:00:58,500 --> 00:01:01,000
One man. He looks after the lamp.

23
00:01:01,500 --> 00:01:03,500
You mean there is a new Keeper?

24
00:01:04,000 --> 00:01:06,000
<i>There is always a Keeper.</i>
```

</details>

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

1. **读取。** 每条字幕变成一个单元。`wy.Unit` 的第一个参数是要翻译的文字，第二个归你自己用。
   序号和时间轴放在这里，不会发给模型，也就不会被改坏。
2. **翻译。** `translate` 接收一个单元列表，按相同顺序返回译文，每个单元一份。
   模型漏译或合并了几段时，引擎会重新询问，最后仍不行就报错，不会让译文错位。
3. **写出。** 序号和时间轴从 `unit.meta` 取回，文字换成译文。

## 问题：每一行都在重新猜

模型一次只看到一行，不知道前面说过什么：

- 第 2 行说 “My sister wrote it.”，模型不知道 it 是一本书。
- `Keeper` 出现在第 5、6、15、23、24 行。它可以译成“守灯人”“看守人”或“守护者”，单看哪一行都没错，
  但如果几种译法混着用，观众会以为说的是几个人。

所以要多告诉模型三件事：

| 告诉模型 | 参数 | 解决什么 |
|---|---|---|
| 你的要求 | `prompts` | 语气、长短、风格 |
| 刚才的译文 | `context` | 代词指谁，上下句怎么衔接 |
| 固定的译名 | `glossary` | 同一个名字每次都译得一样 |

`context.py` 加上了这三样，读取和写出没有变：

```python
# context.py
from pathlib import Path

import wenyi_core as wy

INSTRUCTIONS = """
These are film subtitles.
Keep every line short enough to read in two seconds.
Use natural spoken language and keep each speaker's tone.
"""
NAMES = {
    "Keeper": "守灯人",
    "Ines": "伊内丝",
    "Gull Rock": "鸥岩岛",
    "Long Tide": "长潮",
}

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
    targets += engine.translate([unit], context=recent, glossary=NAMES)

blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("context.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `prompts` 里的文字会追加到文译内置的提示词后面。
- `context` 可以是任何文字，模型只参考，不翻译。这里是最近三条译文，换成剧情梗概也可以。
- `glossary` 是一个字典：原文里的写法，以及你定好的译法。

**有了上下文，为什么还要术语表？** 因为上下文只管得到附近。第 15 行的 `Keeper` 上次出现在第 6 行，
早就不在最近三条里了，模型又得重新猜。多带一些译文能管得远一点，但每次请求都更贵，而且总有够不着的时候。
术语表不受距离影响，隔一行还是隔一千行，模型看到的都是同一个译名。

下一步：[保存进度](save-progress.md)，并且一次发送好几行。
