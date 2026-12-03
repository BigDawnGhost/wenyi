# 润色、审校与修订

多看一遍往往能改进译文。这个程序把每一遍都写成单独的步骤。
它翻译一个文本文件，随便找一篇英文故事存成 `story.txt` 即可。

```python
# review.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
steps = ["translate", "polish", "review"]
project = engine.open("review.wenyi", "story.txt", steps=steps)

for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

for batch in project.pending("polish"):
    batch.save(engine.polish(batch))

for batch in project.pending("review"):
    issues = engine.review(batch)
    for issue in issues:
        print(batch.units[issue.index].text)
        print(f"  {issue.type}: {issue.detail}")
    batch.save(engine.revise(batch, issues))

project.write("review.txt")
```

三个循环共用一个项目文件，每个循环都能看到上一个循环的结果，原理见[项目与步骤](projects.md)。

## 润色

`polish` 改进措辞和行文。它看得到原文，所以不会偏离原意。和 `translate` 之后一样，
链接和斜体会跟着文字走。

最重要的段落可以用 `engine.translate(batch, precise=True)`：先写三份独立初稿，再合成一份。
普通翻译用一次请求的地方，它用四次。

## 审校与修订

`review` 对照原文和译文，返回发现的问题，自己不改任何内容。`revise` 只重写有问题的单元，
其余原样返回。两者交给你的都是普通的 Python 值，所以中间可以加入你自己的判断：
忽略某类问题，或者交给人来决定。

```python
issues = engine.review(batch)
serious = []
for issue in issues:
    if issue.type in ("missing", "mistranslation"):
        serious.append(issue)
targets = engine.revise(batch, serious)
```

<a id="evidence"></a>

## 对照全文核实问题

只看得到一个批次的审校，可能误判一个十章之前就出现过的名字。`verify` 会先查清楚，再让人据此修改。
它需要整个项目，以及写明位置的问题：

```python
from dataclasses import replace

issues = []
for batch in project.pending("review"):
    for issue in engine.review(batch):
        issues.append(replace(issue, index=batch.positions[issue.index]))

units = project.units()
for issue in engine.verify(project, issues):
    if issue.verified:
        print(units[issue.index].text, issue.detail)
```

`review` 从批次的开头计数。`batch.positions` 说明这些单元在项目里的位置，
`replace` 则复制一份问题，换上这个位置。

查实有误的问题会被驳回，针对同一个名字的矛盾建议会统一裁定。没能核实的问题仍会返回，
但 `verified=False`，这段程序没有理会它们。已完成的核实保存在项目里，后面的请求失败时不必重新付费。
