# 保持译名一致

在[第一个翻译器](first-translator.md)里，术语表是你自己写的。长文里的名字多得列不完，
有些要读到才知道，所以让程序边译边记：

```text
翻译一批 → 从译文里找出新名字 → 记进术语表 → 翻译下一批时照着用
```

存成 `names.py`：

```python
# names.py
from pathlib import Path

import wenyi_core as wy

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("names.wenyi", units)

# Start with the names you have already decided on.
project.glossary.add("Keeper", "守灯人")
project.glossary.add("Ines", "伊内丝")

for batch in project.pending("translate", tokens=80):
    targets = engine.translate(batch)
    # Learn the new names first, then save the batch.
    for term in engine.extract_terms(batch, targets):
        project.glossary.add(term)
    batch.save(targets)

for term in project.glossary:
    print(term.source, "→", term.target)

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("names.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `project.glossary` 是保存在项目文件里的术语表。翻译一个批次时，引擎会自己去查，不用再传 `glossary`。
- `engine.extract_terms(batch, targets)` 对照原文和译文，返回其中的名字和实际用的译法。
  每批多一次请求。
- `add` 先到先得：已经有译法的名字不会被覆盖。你定的译名最先加入，所以以你的为准；
  其他名字以第一次出现时的译法为准。
- 先记名字，再保存。程序中途停下时，没保存的批次下次会重做，名字不会漏记。

程序最后打印术语表，结果可能是这样：

```text
Keeper → 守灯人
Ines → 伊内丝
The Lighthouse → 《灯塔》
Gull Rock → 鸥岩岛
Long Tide → 长潮
```

## 每一批看到什么

引擎只把本批出现的名字告诉模型，所以术语表再长，翻译请求也不会跟着变长。如果学到的是上面这些名字，三批的情况就是：

| 批次 | 请求里的译名 | 译完学到 |
|---|---|---|
| 第 1–8 行 | Keeper、Ines | The Lighthouse、Gull Rock、Long Tide |
| 第 9–17 行 | Keeper、Ines、Long Tide | |
| 第 18–24 行 | Keeper、Ines、Gull Rock | |

`Gull Rock` 在第二批里没有出现，到第三批仍然是第一批定下的译法。

## 改一个译名

不喜欢“长潮”，想改成“大潮”？先改术语表，再重译没有用上新译名的行。存成 `rename.py`：

```python
# rename.py
import wenyi_core as wy

project = wy.Project("names.wenyi")
project.glossary.set("Long Tide", "大潮")


def is_outdated(unit):
    for term in project.glossary.matching([unit]):
        if term.target not in str(unit.target):
            print(unit.target)
            return True
    return False


project.redo("translate", where=is_outdated)
```

```bash
uv run rename.py
uv run names.py
```

- `set` 会覆盖已有的译法。原文要照抄打印出来的写法，否则会变成另一条术语。
- `where` 接受一个函数，对每个单元回答“是”或“否”。`is_outdated` 检查译文里有没有术语表规定的译法，
  没有就打印这一行，并让它重译。
- `names.py` 第二次运行时只翻译这几行，其余译文不变。

这个函数也能用来检查全文的译名。它只比较文字，所以用“他”代替了名字的行也会列出来，这样的译文不一定有错。

想在翻译之前就定好全部译名，或者由人来裁定分歧，见手册里的[术语表](../manual/glossary.md)。

下一步：[保留变量和斜体](rich-text.md)。
