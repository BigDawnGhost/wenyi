# Python SDK：逐批流程与术语控制

用普通 Python 循环决定下一步。这里的“流式”是**按需拉取段落批次**，不是逐 token 输出：
你不取下一批，不会提前读取；你不调用下一步，不会自动翻译、抽术语或保存。
输入可以是生成器、数据库游标或 `book.passages()`；`parse_book` 本身仍读取完整文档。

## 自带术语表，自己选抽取范围

```python
from wenyi_core.sdk.batches import iter_batches
from wenyi_core.sdk.steps import Passage, edit_targets, select_passages
from wenyi_core.sdk.terms import collect_terms, term_snapshot

rows = (Passage(str(i), s) for i, s in enumerate(("Ada arrived.", "The tide turned.", "Ada left.")))
batches = iter_batches(rows, size=2)
first = next(batches)  # No third passage has been pulled.
glossary = {"tide": "潮汐"}
terms_for_request = term_snapshot(glossary)  # A detached, ordered snapshot.
scope = select_passages(first, only="0")
```

文本步骤、模型任务、审校证据和 `book.add_terms` 都接受 `{原词: 译名}` 字典，
也接受可迭代的 `GlossaryTerm`（保留别名、读音、备注等）。术语表由你的代码或数据库维护。
想在**译前**抽取？传自己的提取函数；SDK 不为它内置模型或提示词：

```python
def lookup_people(passages, current_terms):
    known = {t.source for t in current_terms}
    if "Ada" not in known and any("Ada" in p.source for p in passages):
        return {"Ada": "阿达"}
    return {}

proposals = collect_terms(first, lookup_people, only={"0"}, glossary_terms=glossary)
assert "Ada" not in glossary  # Nothing adopted implicitly.
for term in proposals:
    glossary.setdefault(term.source, term.target)  # Or reject/record a conflict in your DB.
```

回调只收到选中的段落和术语快照。可以查自己的术语服务、调用模型或运行规则。
传入跨章节的段落窗口即可跨章抽取；不传 `only` 就处理整个输入范围；
`only=[]` 时不会调用提取函数。

## 发送前改提示词，拿到结果后改译文

```python
from wenyi_core.config import Config
from wenyi_core.sdk.clients import model_client
from wenyi_core.sdk.steps.models import translate_step

config = Config(source_lang="en", target_lang="zh")
model = model_client(lambda r: '{"translations":["阿达到了。","潮水转向了。"]}')
step = translate_step(config, client=model, glossary_terms=glossary)
pending = step.prepare(first)
messages = pending.messages
messages[0]["content"] += "\nUse the editor's preferred short sentences."
draft = pending.run(messages=messages)
edited = edit_targets(draft, {"0": "阿达抵达了。"})
assert draft[0].target == "阿达到了。" and edited[0].target == "阿达抵达了。"
```

`run(messages=...)` 显式发送编辑后的单次请求，不偷偷走官方追问或换回默认提示词。
仍需遵守初译或润色原有的输出协议。它不改变原先准备好的消息；不传参数的 `run()`
仍发送原版本。`edit_targets` 不调用模型，按 ID 返回新候选，未选段不变。若整批没有
模型工作，则没有可编辑的请求。

## 从改稿里抽术语，或者跳过

```python
from wenyi_core.sdk.tasks import ModelTasks

term_model = model_client(lambda r: '{"terms":[{"source":"Ada","target":"阿达","type":"person"}]}')
tasks = ModelTasks(config, client=term_model)
observed = tasks.extract_glossary(edited, only={"0"}, glossary_terms=glossary)
# Deliberately do not change the glossary, start polishing, or write back the book.
second = next(batches)
next_step = translate_step(config, client=model, glossary_terms=glossary)
preview = next_step.prepare(second)
```

与 `collect_terms` 不同，`extract_glossary` 用的是官方已有的**原文／译文对提取器**。
只有选中的段落必须已有译文。可以改稿前抽、改稿后抽、累计几批再抽，也可以一直不抽。
更新术语或配置后，为下一批重新构造步骤即可，旧步骤继续使用原快照。
其他模型任务可以用[逐请求提示词回调](models.md)，在每次请求发出前决定文案。
需要临时改变指令时优先用这些内存接口，不要在同一个已保存的整书修订号下改变规则。
见[可运行的完整离线循环](../../../../examples/sdk/streaming.py)。
