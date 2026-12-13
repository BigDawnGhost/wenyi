# 项目与步骤

项目文件保存你的单元和每个步骤的结果。本页说明几个步骤怎样共用一个文件。
基本的循环见[保存进度](../getting-started/save-progress.md)。

## 步骤是一层一层叠起来的

每个步骤把自己的结果叠在前面步骤的上面。`pending("polish")` 给出的单元，
`target` 就是 `"translate"` 的结果；读取项目时看到的是最上面一层：

| 原文 | `translate` | `polish` | `review` | `project.units()` 得到 |
|---|---|---|---|---|
| 第一句 | 初稿 | 改进稿 | 修订稿 | 修订稿 |
| 第二句 | 初稿 | 被 `where` 排除 | 还没轮到 | 初稿 |

下面的层都还在，可以拿两层来比较。这段代码读取 [review.py](review.md) 的项目文件：

```python
import wenyi_core as wy

project = wy.Project("review.wenyi")
for before, after in zip(
    project.units("translate"), project.units("polish")
):
    if str(before.target) != str(after.target):
        print(before.target)
        print(f"  → {after.target}")
```

## 跳过一部分

写一个函数，对每个单元回答“是”或“否”，再作为 `where` 传入：

```python
def is_long(unit):
    return len(str(unit.text).split()) > 2


batches = project.pending("polish", where=is_long)
```

跳过的单元沿用下面一层的结果，不需要另外记录。

<a id="order"></a>

## 步骤的顺序

如果不指定顺序，新步骤会在你第一次调用 `pending` 时叠到最上面。步骤多了，最好一次写明：

```python
steps = ["translate", "polish", "review"]
project = engine.open("review.wenyi", "story.txt", steps=steps)
```

这样步骤名写错会直接报错，而不是变成一个新步骤。以后也可以往列表中间插入步骤。
已有的结果会保留，直到新步骤在它们下面保存了内容：建立在旧文本之上的结果这时才会丢弃，并在日志里留下警告。

<a id="redo"></a>

## 重新执行

`project.redo("polish")` 丢弃这个步骤的结果，以及建立在它上面的所有后续结果；
用 `where=` 可以只针对部分单元。改提示词或换模型不会自动丢弃任何内容，原文改了则会。

## 记住其他东西

`project.data` 是同一个文件里的字典，可以存放任何 JSON 值：概要、报告，或者“某件事已经做过”的标记。
`project.glossary` 是同一个文件里的[术语表](glossary.md)。

```python
project.data["checked by"] = ["Alice"]
```

读取得到的是副本。改动读出来的列表或字典之后，要重新赋值一次。

## 出错的时候

如果请求失败，例如断网或密钥被拒绝，程序会报错停下。这一批不会保存任何内容，重新运行程序即可继续。

如果模型有回答、但回答不可用，各个方法的做法不同。`translate` 会重新询问，最后仍不行就报错；
`review` 直接报错。`polish` 这类在已有内容上改进的方法，则记录一条警告并保留原样。
每个方法的具体行为见[参考](../reference/errors.md#unusable-replies)。

有一个空隙需要知道：保存一个批次，和你在保存之后做的事，是两个时刻。
程序如果恰好在中间停下，这一批已经算完成，不会再被处理。
所以每批都要做的事应该放在保存之前，例如[提取术语](../getting-started/consistent-names.md)。

## 一个文件，一个用途

每种目标语言、每个程序各用一个项目文件。引擎会拒绝打开属于别的语言的文件。文译的应用有自己的书籍状态：
它们看不到你的项目文件，`wy.Project` 也打不开它们的项目。
