# Glossaries

In a long text the same name must be translated the same way each time. A glossary is
a list of such decisions. The simplest one is a dictionary:

```python
names = {"The Lighthouse": "《灯塔》"}
targets = engine.translate(batch, glossary=names)
```

Every project also has a glossary of its own, `project.glossary`. When you translate, polish or
review a batch, the engine uses the terms of it that occur in the batch.

To have the model build it, you must choose when. The two programs here show both opinions.
They translate a text file; save any English story as `story.txt`.

## First read everything, then translate

There is no ready-made method for this one, so the program brings its own prompt:

```python
# terms_first.py
import wenyi_core as wy

PROMPT = """List the names of people, places and works in this English text.
Give each one a Chinese translation that fits all of its uses.
Return JSON: {"names": [{"source": "...", "target": "..."}]}

"""

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("terms_first.wenyi", "story.txt")

# Read everything and agree on the names.
# The glossary is saved, so this happens once.
if len(project.glossary) == 0:
    text = "\n".join(str(unit.text) for unit in project.units())
    answer = engine.ask_json(PROMPT + text, label="my.names")
    for name in answer["names"]:
        project.glossary.add(name["source"], name["target"])

# Then translate.
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

project.write("terms_first.txt")
```

`engine.ask_json` sends the prompt and returns the parsed answer.

## Learn names from what was just translated

`engine.extract_terms` compares source and translation and returns the terms that were used:

```python
# terms_along.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("terms_along.wenyi", "story.txt")

for batch in project.pending("translate"):
    batch.save(engine.translate(batch))
    # Learn names from what was just translated.
    for term in engine.extract_terms(batch):
        project.glossary.add(term)

project.write("terms_along.txt")
```

## Which one?

| | Before translating | While translating |
|---|---|---|
| First batch | Already uses the agreed names | Has no terms yet |
| Translations | Chosen without seeing a finished sentence | Taken from sentences that were translated in context |
| Cost | One request over the whole text; split a long text yourself | One extra request per batch |
| Corrections | You can edit the list before paying for the translation | Edits only affect later batches; earlier ones need `redo` |

You can do both, skip some batches, or extract once per chapter. It is your loop. A whole
chapter shows some terms more clearly than a batch does:

```python
glossary = project.glossary
chapter = []
for unit in project.units("translate"):
    if unit.group == "chapter 0":
        chapter.append(unit)
for term in engine.extract_terms(chapter, known=glossary):
    glossary.add(term)
```

## Who wins

`glossary.add` keeps the translation it already has. `glossary.set` replaces it. Whether the
first or the latest choice wins is your decision, and so is asking a person:

```python
for term in engine.extract_terms(batch):
    known = glossary.get(term.source)
    if known is not None and known.target != term.target:
        print(f"{term.source}: {known.target} or {term.target}?")
    glossary.add(term)
```

`extract_terms` takes the translation from the units you pass. To prefer the first
appearance in the work, pass the earlier units as `history=`.
