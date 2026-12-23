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
A `￼` stands for an image, a formula or a note. Replacing other words keeps it in place; a
rewrite must place each one where it belongs. Read its `hint` before deciding where. In
`小鳥遊〘たかなし〙` the brackets hold the printed pronunciation. Use it to tell names apart,
never copy it into a translation. The [API reference](api.md#editor) has the exact rules.
Continuation segments can belong to a single logical paragraph. Check neighboring
slices, do not invent new segment IDs. Inspect exported
placements and note return paths; flag unsupported layout changes instead of flattening
content to get a match.
