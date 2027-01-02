"""A note link whose only content is its superscript marker."""

import pytest
from bs4 import BeautifulSoup
from wenyi_core.formats.markup.annotations import _annotation_roots


@pytest.mark.parametrize(
    "link",
    [
        '<a id="r1" epub:type="noteref" href="n.xhtml#n1"><sup>1</sup></a>',
        '<a class="footnote-ref" id="fnref1" role="doc-noteref" href="n.xhtml#n1"><sup>1</sup></a>',
        '<a href="n.xhtml#n1"><sup>1</sup></a>',
    ],
)
def test_link_holding_only_a_superscript_is_a_point_note(link):
    block = BeautifulSoup(f"<p>listened.{link}</p>", "html.parser").p
    assert block is not None

    roots = _annotation_roots(block, "s1", "c.xhtml")

    assert [(r["mode"], r["marker_text"], r["relation"]) for r in roots.values()] == [
        ("point", "1", "noteref")
    ]
