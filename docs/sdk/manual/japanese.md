# Japanese: readings and forms of address

Japanese fiction has two peculiarities: pronunciation is printed above some words, and one person is
addressed in several ways. This page shows both with a short text, translated into Chinese. It uses
the loop from [keep names consistent](../getting-started/consistent-names.md).

Save this text as `school.html`:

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

And this as `japanese.py`:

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

## Readings

The model is shown the readings in `<ruby>` with a mark around them. This is how it sees the first
sentence:

```text
「小鳥遊〘たかなし〙先輩、灯台の鍵はどこですか」
```

It knows that this is only pronunciation and leaves it out of the translation. For a book with
readings everywhere, `readings="ignore"` removes them. The other choices are described under
[pronunciation above words](prompts.md#readings).

## Forms of address

The engine has built-in rules for honorifics from Japanese to Chinese: 先輩 becomes 前辈, for example,
and ちゃん becomes 小 before the name. You only write down your own decisions:

| What you want to say | Where | Example |
|---|---|---|
| How a name is translated | A term of type `person` | `小鳥遊` → 小鸟游 |
| A form of address has its own translation | Another term, of type `appellation` | `湊ちゃん` → 小凑 |
| A different spelling with the same translation | `aliases` | `タカナシ` is 小鸟游, too |
| Whether a character is male or female | `gender` | The last sentence has no subject; the model can choose 她 (she) |
| A rule for everyone | `prompts` | `さん` is never translated |

A form you have not listed, such as `湊君`, is translated by the model first. `extract_terms` then
records it, and later batches use it.

Japanese has no spaces between words, so terms are found by their characters alone: `湊` is also found
in the place name `湊町`. If that happens, add `湊町` to the glossary as well, and the model can tell
them apart.
