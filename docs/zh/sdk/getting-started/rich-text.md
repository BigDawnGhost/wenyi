# 变量与斜体

文本里常有不是文字的东西。在游戏台词 `The ferry costs {price} coins.` 里，
模型应该移动 `{price}`，但绝不能翻译它。在 `Did you read <i>The Lighthouse</i>?` 中，
标签属于某几个词，翻译之后这几个词可能换了位置。到目前为止，模型把这些标签当成普通文字，
有可能改动或者弄丢它们。

引擎为这两种情况各准备了一个概念：

| | 用于 | 处理方式 |
|---|---|---|
| **占位符**（`Placeholder`） | 变量、公式、图片，即本身不是文字的对象 | 跟着句子一起走，模型可以移动它，但不能改动它 |
| **区间**（`Span`） | 斜体、粗体、链接，即套在文字上的样式 | 先翻译文字，再由引擎在译文里找到对应的词 |

## 变量

把这几句游戏台词存成 `sample.json`：

```json
{
  "harbor": {
    "greeting": "Welcome back, {player}!",
    "fare": "The ferry costs {price} coins. You have {coins}."
  },
  "lighthouse": {
    "door": "The door is locked.",
    "note": "{keeper} left a note for you."
  }
}
```

再把程序存成 `game.py`：

```python
# game.py
import json
from pathlib import Path

import wenyi_core as wy

# Read the lines and protect the variables.
scenes = json.loads(Path("sample.json").read_text(encoding="utf-8"))
units = []
for scene, lines in scenes.items():
    for key, line in lines.items():
        text = wy.protect(line, r"\{\w+\}")
        units.append(
            wy.Unit(text, {"scene": scene, "key": key}, group=scene)
        )

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("game.wenyi", units)
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

# Write the translations back to where the lines came from.
for unit in project.units():
    scene, key = unit.meta["scene"], unit.meta["key"]
    scenes[scene][key] = unit.output.with_fallback().render()
text = json.dumps(scenes, ensure_ascii=False, indent=2)
Path("game.zh.json").write_text(text + "\n", encoding="utf-8")
```

- `wy.protect(line, r"\{\w+\}")` 把所有形如 `{name}` 的内容变成占位符。第二个参数是
  [正则表达式](https://docs.python.org/zh-cn/3/howto/regex.html)。
- `group=scene` 把场景分开：一个批次不会同时包含两个场景，一个场景也不会成为另一个场景的上下文。
- `engine.translate` 会用一次小请求，把模型弄丢的变量放回去。什么都没丢就不花钱。
- `with_fallback()` 是最后的保险：仍然找不到位置的变量补到句末，因为少了 `{price}` 游戏会出错。
  `render()` 返回普通文字。

## 斜体

字幕的标签套在文字外面，`italics.py` 把它们一段一段读进来：

```python
# italics.py
import re
from pathlib import Path

import wenyi_core as wy

# Read the subtitles and turn <i> tags into spans.
subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    builder = wy.RichTextBuilder()
    for part in re.split(r"(</?i>)", text):
        if part == "<i>":
            builder.open("i")
        elif part == "</i>":
            builder.close()
        else:
            builder.text(part)
    units.append(
        wy.Unit(builder.build(), {"number": number, "timing": timing})
    )

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("italics.wenyi", units)
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))


# Put the tags back, wherever their words ended up.
def add_tag(words, tag):
    return f"<{tag}>{words}</{tag}>"


blocks = []
for unit in project.units():
    text = unit.output.with_fallback().render(span=add_tag)
    lines = [unit.meta["number"], unit.meta["timing"], text]
    blocks.append("\n".join(lines))
Path("italics.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

`wy.RichTextBuilder` 按阅读顺序拼出文本：`open` 开始一个区间，`close` 结束它。
传给 `open` 的内容由你决定，这里是标签的名字。

译完之后，引擎去译文里找同样的词。每个区间需要一次小请求，除非它覆盖整行。
它不会瞎猜：没有可靠位置的区间，`with_fallback()` 会放弃，少一处斜体并无大碍。

`render` 会对每个区间调用 `add_tag`，传入其中的文字和标签的名字。

## 一个循环，适用所有格式

比较这两个程序：它们读写的文件完全不同，中间的循环却一字不差。你以后写的每一种格式都是如此。
写自己的格式时，可以对照手册里的[清单](../manual/formats.md)。

下一步：[翻译第一本书](first-book.md)。
