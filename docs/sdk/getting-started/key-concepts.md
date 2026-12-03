# Key concepts

Whatever the format, translating a file takes three steps:

```text
extract     file → text in reading order, plus your own metadata
translate   the same list, with a translation for each item
write       that list → file
```

The engine does the middle one. The ends belong to the format. You will meet these words on every
page:

- A **unit** (`wy.Unit`) is one item of that list: a subtitle, a paragraph, a line of game dialogue.
  You decide what a unit is. Metadata such as a subtitle's timing goes into `unit.meta`, which the
  engine stores but never looks at.
- A **format** is a few lines of code at each end that turn a file into units, and units into a file.
  EPUB, Word and other common documents are ready to use; you write the others. The engine only ever
  sees units, so one translation loop serves every format.
- The **engine** (`wy.Engine`) knows your model and the two languages. It has one method for each
  job, such as `translate` and `review`. You give it units and get results back. It changes nothing
  by itself.
- A **project** (`wy.Project`) is a file that remembers finished work. It hands out what is left in
  **batches** and saves the results, so an interrupted program can continue.
- A **glossary** (`wy.Glossary`) records how names and fixed expressions are translated, so that a
  name is the same from beginning to end. Every project has one.
- A **workflow** is the loop that calls the engine. Yours can be five lines long. The official one is
  included as `wy.BookWorkflow`.

Next: [set up](setup.md) the package and try it without spending anything.
