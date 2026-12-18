# 编写格式

一种格式就是程序首尾的代码：开头把文件变成单元列表，结尾把单元写成文件。
不需要继承类，也不需要注册。[字幕和游戏文本](../getting-started/rich-text.md)的程序是完整的例子。
EPUB、Word 等文档已经有现成的 [`read` 和 `write`](../reference/documents.md)。

## 读取

- 按阅读顺序返回单元，这个顺序决定了哪些内容会成为上下文。
- 一个单元大约是一个段落，或者读者眼中完整的一块。一次请求放不下的长文本由引擎自己拆开，再合起来。
- 回写时需要的东西都放进 `meta`，例如时间轴或位置。
- `meta` 以及区间、占位符的数据只能放普通 JSON 值：键为字符串的字典、列表、字符串、
  数字、布尔值和 `None`。其他类型（例如元组）项目会拒绝保存。

还有三个可选参数能帮到引擎：

| 参数 | 用途 |
|---|---|
| `role` | 标题设为 `"title"`。不适合充当上下文的文字另取一个名字，例如 `"label"`。默认是 `"body"`。 |
| `group` | 把属于同一部分的文本归到一起，例如一个场景或一章。批次不会跨组；上下文也不跨组，但文档的章节之间例外。 |
| `id` | 用于本身就有名称的条目，必须唯一。不填时按文本内容识别单元，内容重复的按先后顺序区分。 |

## 保护不是文字的东西

单元文本里的一切都可能被翻译，其余的要先取出来：

| 你的格式里有 | 使用 |
|---|---|
| 套在文字上的标签：斜体、链接、颜色 | `builder.open(data)` … `builder.close()` |
| 句子里的变量、公式或图片 | `builder.placeholder(data)`；语法简单时用 `wy.protect(text, pattern)` |
| 附着在前面文字上的标记，例如脚注号 | `builder.placeholder(data, note=True)` |

`data` 归你所有，放入回写这一项所需的内容。如果它是字符串，模型能看到，
这对 `{player}` 这样的名字有帮助；否则可以传入 `hint=`，例如 `hint="photo of the harbor"`。

占位符随句子一起走，注释则不是：模型翻译时不带着它，之后由引擎找到它的位置。
这样注释号就不会干扰措辞。

```python
builder = wy.RichTextBuilder()
builder.text("See ")
builder.open({"link": "map.html"})
builder.text("the map")
builder.close()
builder.placeholder("<br>", hint="line break")
builder.text("before you go.")
text = builder.build()
```

文件里难免有错误。标签打开了却没有关闭时，`build` 会报错。这样的文字宁可原样保留，
写成 `wy.Unit(line)`，也不要去猜。

## 写出

回写时使用 `unit.output`。它是译文；还没有译文时是原文，所以没翻完的项目也能导出。

`output.render(...)` 把富文本变回你的语法。不是普通文字的部分，它会调用你的函数：

```python
def add_link(words, data):
    return f'<a href="{data["link"]}">{words}</a>'


line = text.render(span=add_link)
```

`placeholder=` 接受写出对象的函数，`text=` 接受转义普通文字的函数。数据是字符串的对象不需要函数。
没有可靠位置的项目怎么办，由你决定：

- `output.with_fallback().render(...)` 把丢失的对象补到末尾，放弃丢失的样式。
  缺少对象就会出错的场合用它，例如游戏文本。
- `output.render(...)` 两者都不写出，缺少对象时记录一条警告。
- `output.unresolved` 列出这些项目，供你按自己的规则处理。

如果你的格式需要逐段添加文字和对象，而不是拼出一个字符串，用 `iter_runs()`。
在上面的例子中，只有 `the map` 带链接，换行符是单独的对象：

```python
for run in text.iter_runs():
    styles = [span.data for span in run.spans]
    if run.placeholder is not None:
        print("object", run.placeholder.data, styles)
    else:
        print("text", run.text, styles)
```

每个 [`TextRun`](../reference/text.md#textrun) 都带有覆盖它的全部区间。
如果整句还有一层粗体，`the map` 这个片段就会同时带有粗体和链接。

## 检查

先去掉翻译：读出单元，马上写出来，再把新文件和原文件比较。这时 `unit.output` 就是原文，
所以两者必须相同。

然后用[假模型](../getting-started/setup.md#dry-run)跑一遍，看看真模型会看到什么。
