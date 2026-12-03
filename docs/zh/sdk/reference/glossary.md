# 术语

## Glossary

```python
wy.Glossary(terms=())
glossary.add(term, target="", **details)  # -> bool
glossary.set(term, target="", **details)
glossary.get(source)  # -> Term | None
glossary.remove(source)
glossary.matching(texts)  # -> list[Term]
```

有序的术语集合，同一个原文写法只有一条。凡是接受术语表的地方，也可以传入术语列表或 `{原文: 译文}` 字典。
`len`、`in` 和遍历的用法与普通集合相同。

| 方法 | 含义 |
|---|---|
| `add(source, target, ...)` | 添加术语并返回 `True`；已有同名术语时保留原来的，返回 `False`。也接受 `Term`。 |
| `set(...)` | 添加术语，或覆盖同名术语。 |
| `get(source)`、`remove(source)` | 读取或删除术语。 |
| `matching(units)` | 原文或别名出现在这些单元里的术语。 |

## Term

```python
wy.Term(
    source,
    target,
    reading="",
    type="term",
    gender="",
    aliases=[],
    first_chapter=None,
    note="",
    status="ok",
)
```

| 字段 | 含义 |
|---|---|
| `source`、`target` | 原文中的写法，以及译文 |
| `type` | `person`、`appellation`、`honorific`、`speech`、`fixed_expression` 或 `term` |
| `aliases` | 原文中的其他写法 |
| `gender` | 帮助选择代词 |
| `reading` | 日文名字的读音 |
| `note` | 关于这条术语的事实，术语出现时模型能看到 |
