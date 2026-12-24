# 改造内置流程

官方的书籍流程比一个小循环做得更多：归纳文风、记录互相矛盾的术语、把所有标题放在一起翻译、
对全书做多轮审校，再加以修订。`wy.BookWorkflow` 负责运行整个流程，并让你改变自己在意的部分：

```python
# workflow.py
import wenyi_core as wy

SKIPPED = ["Copyright", "References", "Index"]


# Leave some chapters and all footnotes in the original language.
def wanted(unit):
    return unit.meta["chapter_title"] not in SKIPPED and unit.role != "note"


engine = wy.Engine(
    "deepseek",
    "en",
    "zh",
    prompts={
        "translate": "Keep the names of ships in English.",
        "polish": "Prefer short sentences.",
    },
    readings="ignore",
)
workflow = wy.BookWorkflow(
    engine, folder="book-work", select=wanted, review=False
)
result = workflow.run("book.epub", "book.zh.epub")
print(result.files)
```

模型、语言、提示词和读音都属于引擎，和自己写循环时一样。

`folder` 保存全部进度，再次运行程序即可继续。它的格式与 CLI 的状态相同，
所以把 `paths.state_dir` 设为这个目录后，`wenyi status` 等命令也能读取它。

<a id="select"></a>

## 跳过一部分：`select`

`select` 会逐个收到段落，形式与 `wy.read` 返回的 `Unit` 相同，由它回答是否翻译。
程序看的是章名，以及标记脚注正文的角色 `"note"`。也可以看文字本身：`"©" not in str(unit.text)`。
长段落在流程里分成几部分翻译，但 `select` 收到的仍是整段，回答对整段生效。

被排除的内容按原文写出，不参与任何步骤，所以也不花钱。之后可以改主意，书译完了也可以：
换一个 `select` 再运行，新选中的段落会被翻译，或者从中断处接着翻；新排除的段落重新按原文写出。
它们的译文不会删除，再次选中时直接恢复，不发请求。这样运行时，改动过的章节会重新生成概要。
`export` 不发任何请求：它按传入的 `select` 写出，但不会记住这个选择。不传 `select` 时，
沿用上一次运行的选择。

## 改变提示词、模型和读音

这些都是引擎的设置：[提示词](prompts.md)、[模型](models.md)和[读音](prompts.md#readings)。
写法与自己的循环相同，例如 `prompts={"translate": ...}` 和 `models={"extract_terms": ...}`。

新的要求只用于还没做完的部分，译好的文字不会重译。改了 `summarize` 的提示词会重新生成概要，
改了 `review` 的会重新审校。

## 注释

翻译引用脚注的句子时，通常会附上脚注正文作为参考，`note_context=False` 可以不附。
如果脚注本身不想翻译，就像这个程序一样用 `select` 排除。

<a id="steps"></a>

## 替换步骤：`steps`

有时只改措辞要求还不够，你想在官方流程中间运行自己的代码。只有这里需要写一个类。
引擎的每个方法背后都有一个[步骤](../reference/steps.md)，你写一个它的变体，
把流程所调用的方法换成自己的版本。对 `Translator` 来说是 `draft`，它接收和返回的都是普通字符串：

```python
class MyTranslator(wy.Translator):
    def draft(self, texts, **context):
        draft = super().draft(texts, **context)
        targets = []
        for target in draft.targets:
            targets.append(target.replace("...", "……"))
        return wy.Draft(tuple(targets))
```

用 `steps={wy.Translator: MyTranslator}` 传入。你也可以不调用 `super().draft`，
而是去问自己电脑上的翻译程序。有两点要注意：

- 保留文字里的 `〘object:…〙`，它代表公式、图片之类的对象。
- 像这里一样返回新的 `wy.Draft`。如果只是改动原来那份，它仍带着与模型的对话，
  润色就会从模型自己的版本继续。

流程会调用哪些方法，见[参考](../reference/steps.md)。已保存的审校和概要按提示词与模型识别，
不看你的代码。子类的行为改变后，请换一个新的 `folder`。

## 设置

其他关键字都是官方流程的设置，例如 `polish=False`、`review=False` 或
`translation_mode="three_draft_synthesis"`。完整清单见[配置参考](../../reference/configuration.md#流程设置)，
各项的费用见[翻译流程](../../guide/pipeline.md)。其中两项可以让
[PDF 保留原来的页面](pdf.md#在内置流程中使用)。即使引擎来自 `Engine.from_config`，
也要在这里传入这些设置：它不读取配置文件的 `pipeline` 部分。

程序设置了 `review=False`。不写这一项，流程还会审校并修订全书，请求数会多出不少。

有一点与你自己的循环不同：流程把润色、学习术语和放置样式看作可有可无，
这类请求失败时只记录警告，然后继续。

## 如果还不够

想改变工作的先后顺序，或者增加一个阶段，请[编写自己的流程](own-workflow.md)。
