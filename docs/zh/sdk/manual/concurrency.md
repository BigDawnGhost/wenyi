# 同时翻译几个批次

普通的循环译完一批再译下一批。这样质量最好，因为每一批都能看到上一批；但也最慢。

这个程序改为一轮同时处理八批。它翻译一个文本文件，找一篇较长的英文存成 `story.txt` 即可。

```python
# waves.py
import wenyi_core as wy

SIZE = 8

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("waves.wenyi", "story.txt")


def translate(job):
    batch, context = job
    return engine.translate(batch, context=context)


batches = project.pending("translate", tokens=400)
for start in range(0, len(batches), SIZE):
    # Collect the context now, before any batch of this wave is saved.
    jobs = []
    for batch in batches[start : start + SIZE]:
        jobs.append((batch, batch.recent()))
    for job, targets in wy.parallel(translate, jobs, max_workers=SIZE):
        batch, context = job
        batch.save(targets)

project.write("waves.txt")
```

`wy.parallel` 同时对几项工作调用 `translate` 函数，不管谁先完成，都按原来的顺序交出结果。
这里的每项工作是一个批次加上它的上下文。

上下文在一轮开始之前就取好了。如果不传 `context=`，引擎会在其他批次正在保存时去查，
提示词就取决于当时碰巧有哪些批次已经完成，两次运行可能得到不同的提示词。
如果术语表边译边增长，`glossary=` 也要同样处理。

## 代价

代价是一致性。同一轮的批次互相看不到措辞，一个新名字如果同时在两批里首次出现，
就可能有两种译法。一轮的批次越多，这种情况越常见。想少付一些代价，可以：

- [先建术语表](glossary.md)，每一轮从一开始就共用译名。
- 一轮少放几批；或者让互不相关的部分（例如不同场景）同时进行，每个部分内部仍按顺序翻译。
- 把并发用在不依赖前后文的工作上。`revise` 和 `summarize` 自己已经会同时处理几个部分。

<a id="limits"></a>

## 失败与限额

某个请求失败时，不再发起新的请求；已经在进行的仍会交出并保存，然后才抛出错误，重新运行程序即可继续。
这时新一轮的起点变了，上下文与一次跑完的情况不会完全相同。

提供商可能限制同时请求的数量。`wy.Model("deepseek", max_concurrency=4)` 可以控制在限额之内，
不管你开了多少线程。

`align`、`revise`、`summarize` 和 `precise=True` 自己就会同时发出最多四个请求，`translate` 放回样式和
链接时也一样。从八个线程里调用，就可能达到 32 个。用
`wy.Engine("deepseek", "en", "zh", max_workers=1)`，每个线程一次只发一个。

引擎可以由多个线程共用。请像这个程序一样在自己的循环里保存结果，不要在函数里保存，
这样所有内容都会按顺序写入。
