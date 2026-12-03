# Key concepts

Whatever the format, translating a file takes three steps:

```text
extract     file → text in reading order, plus your own metadata
translate   the same list, with a translation for each item
write       that list → file
```

The engine does the middle one. The ends belong to the format.

## Unit

One item of that list is a **unit** (`wy.Unit`): a subtitle, a paragraph, a line of game
dialogue. You decide what a unit is. You also decide what to remember about it, such as a
subtitle's timing, and put that in `unit.meta`. The engine stores `meta` and hands it back,
but never looks inside.

## Format

A **format** is a few lines of code at each end: the first turn a file into a list of units,
the others turn the list into a file. `wy.read` and `wy.write` do this for EPUB, Word and
other common documents. For everything else you write your own. Because the engine only ever sees units,
one translation loop serves every format.

## Engine

The **engine** (`wy.Engine`) knows which model you use and between which languages you
translate. It has one method for each job: `translate`, `polish`, `review` and so on. You give it
some units and get ordinary Python values back. It changes nothing by itself.

There is no pipeline to configure. You write a loop, call a method when you want it, and use
`if` when you do not.

## Project

A **project** is a file that remembers finished work. It hands out the units that are not done
yet, in batches, and saves the results. Interrupt the program, and the next run continues where
it stopped.

## Workflow

A **workflow** is the loop that calls the engine. Yours can be five lines long. The official
one, which the applications use, is included as `wy.BookWorkflow`.

Next: [set up](setup.md) the package and try it without spending anything.
