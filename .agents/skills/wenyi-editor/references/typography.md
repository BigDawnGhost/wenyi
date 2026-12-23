# Distinguish layout from content

Read related nodes together before deciding what constitutes a title or paragraph.
Inline spans may split a single number, word or emphasized phrase. Compare normalized
readings for identification, but edit only the observed text in its original location.
Do not remove nonbreaking spaces, punctuation or line breaks globally.

For example, a heading containing `I`, a break and `Arrival` can correspond to the
navigation label `Chapter One: Arrival`. Keep separate number and subtitle lines if
intentional. A brief page title can be correct. When a line could be an epigraph, poem,
speaker label or running header, compare nearby sections before changing it.

Preserve verse lines, table cells, inline emphasis, captions, ruby and note anchors.
A `￼` (U+FFFC) stands for an image, a formula or a note. Replacing other words keeps it in
place. When `update` rewrites the whole text, write each one where it belongs, in order.
`unit.text.placeholders` lists them in that order: `hint` holds the text of a note or the
markup of an object, and `data["kind"]` says which it is.
When `unit.text.readings` is true, `小鳥遊〘たかなし〙` means that たかなし is printed above
小鳥遊. Use it to tell names apart. Never copy the brackets into a translation.
Continuation segments can belong to a single logical paragraph. Check neighboring
slices, do not invent new segment IDs. Inspect exported
placements and note return paths; flag unsupported layout changes instead of flattening
content to get a match.
