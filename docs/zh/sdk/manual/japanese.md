# 日文：读音与称呼

日文小说有两个特别的地方：汉字上方会标注读音，同一个人又有好几种称呼。这一页用一小段日译中来说明。
它沿用[保持译名一致](../getting-started/consistent-names.md)里的循环。

把这段文字存成 `school.html`：

```html
<h1>灯台の鍵</h1>
<p>「<ruby>小鳥遊<rt>たかなし</rt></ruby>先輩、灯台の鍵はどこですか」</p>
<p>「<ruby>湊<rt>みなと</rt></ruby>君が持っているはずだよ」</p>
<p>小鳥遊は窓の外を見た。雨はまだ降っている。</p>
<p>「湊さんなら、さっき帰りました」</p>
<p>「また？　湊ちゃんは本当に自由だね」</p>
<p>机の上に、タカナシ様と書かれた封筒があった。</p>
<p>開けると、中に鍵が入っていた。</p>
```

再把程序存成 `japanese.py`：

```python
# japanese.py
import wenyi_core as wy

INSTRUCTIONS = "Do not translate さん. Use the name alone."

engine = wy.Engine(
    "deepseek", "ja", "zh", prompts={"translate": INSTRUCTIONS}
)
project = engine.open("japanese.wenyi", "school.html")

# The two characters, and what others call them.
names = project.glossary
names.add(
    "小鳥遊",
    "小鸟游",
    type="person",
    gender="female",
    aliases=["タカナシ"],
)
names.add("小鳥遊先輩", "小鸟游前辈", type="appellation")
names.add("湊", "凑", type="person", gender="male")
names.add("湊ちゃん", "小凑", type="appellation")

for batch in project.pending("translate"):
    targets = engine.translate(batch)
    for term in engine.extract_terms(batch, targets):
        names.add(term)
    batch.save(targets)

project.write("school.zh.html")
```

## 读音

`<ruby>` 里的读音会带着标记交给模型，第一句在它看来是这样：

```text
「小鳥遊〘たかなし〙先輩、灯台の鍵はどこですか」
```

模型知道这只是读音，不会写进译文。处处注音的书可以用 `readings="ignore"` 去掉它们，
其他选择见[标在文字上方的读音](prompts.md#readings)。

## 称呼

引擎自带日译中的敬称规则，例如“先輩”译成“前辈”，“ちゃん”译成“小某”。你只需要写明自己的决定：

| 想说明的事 | 写在哪里 | 例子 |
|---|---|---|
| 名字怎么译 | 一条 `person` 术语 | `小鳥遊` → 小鸟游 |
| 某个称呼有自己的译法 | 另一条 `appellation` 术语 | `湊ちゃん` → 小凑 |
| 换了写法，译法不变 | `aliases` | `タカナシ` 也是小鸟游 |
| 人物的性别 | `gender` | 最后一句没有主语，模型可以据此选“她” |
| 适用于所有人的规则 | `prompts` | `さん` 一律不译 |

没有写明的称呼，例如 `湊君`，由模型先译，再由 `extract_terms` 记下来，后面的批次照着用。

日文的词之间没有空格，所以术语按字面查找：`湊` 也会在地名 `湊町` 里找到。
遇到这种情况，把 `湊町` 也加进术语表，模型就能分清。
