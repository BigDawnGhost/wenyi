# Glossary

## Glossary

```python
wy.Glossary(terms=())
glossary.add(term, target="", **details)  # -> bool
glossary.set(term, target="", **details)
glossary.get(source)  # -> Term | None
glossary.remove(source)
glossary.matching(texts)  # -> list[Term]
```

Ordered terms, one per source spelling. Wherever a method accepts a glossary, a list of terms or
a `{source: target}` dictionary works too. `len`, `in` and iteration work as for a collection.

| Method | Meaning |
|---|---|
| `add(source, target, ...)` | Adds a term and returns `True`, or keeps the existing one and returns `False`. Also accepts a `Term`. |
| `set(...)` | Adds a term or replaces the one with the same source. |
| `get(source)`, `remove(source)` | Read or delete a term. |
| `matching(units)` | The terms whose source or alias occurs in these units. |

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

| Field | Meaning |
|---|---|
| `source`, `target` | The spelling in the source text, and its translation |
| `type` | `person`, `appellation`, `honorific`, `speech`, `fixed_expression` or `term` |
| `aliases` | Other spellings in the source text |
| `gender` | Helps with pronouns |
| `reading` | Pronunciation, for Japanese names |
| `note` | Facts about the term that the model sees where it occurs |
