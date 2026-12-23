"""The same editor must work without a format, a project, or a model."""

import pytest
import wenyi_core as wy
from docx import Document

from tests.engine_books import write_book


def test_one_correction_across_formats(tmp_path):
    text = "没有个性的人，一个性欲者。"
    epub = write_book(tmp_path / "book.epub", {"1.xhtml": f"<p>{text}</p>"}, {})
    doc = Document()
    doc.add_paragraph(text)
    doc.save(tmp_path / "book.docx")
    txt = tmp_path / "book.txt"
    txt.write_text(text, encoding="utf-8")

    def correct(units):
        editor = wy.Editor(units)
        edits = editor.edit()
        for hit in editor.search("个性"):
            if not hit.after.startswith("欲者"):
                edits.replace(hit, "特性")
        assert len(edits.preview()) == 1
        return edits.apply()

    for units in (
        wy.read(epub),
        wy.read(tmp_path / "book.docx"),
        wy.read(txt),
        [wy.Unit(text, object(), id="line")],
    ):
        result = correct(units)
        i = next(i for i, unit in enumerate(units) if unit.text.text == text)
        assert result[i].text.text == "没有特性的人，一个性欲者。"
        assert result[i].meta is units[i].meta
        assert units[i].text.text == text


def test_paired_text_pending_empty_and_duplicate_units():
    units = [
        wy.Unit("Dämon", target=None),
        wy.Unit("Dämon", target=""),
        wy.Unit("Dämon", target="魔鬼与魔鬼"),
    ]
    editor = wy.Editor(units)
    assert list(editor.concordance(source="Dämon", target_not="恶魔")) == units[1:]
    first, second = editor.search("魔鬼", side="target")
    assert first.unit is units[-1] and second.start == 3
    assert editor.context(first.unit, before=1, after=0) == tuple(units[1:])
    edits = editor.edit()
    edits.replace(first, "恶魔")
    edits.update(units[0], target="恶魔")
    result = edits.apply()
    assert [str(u.target) for u in result] == ["恶魔", "", "恶魔与魔鬼"]
    assert units[0].target is None
    with pytest.raises(ValueError, match="another"):
        wy.Editor(units).edit().replace(first, "恶魔")
    edits.replace(first, "重复")
    with pytest.raises(ValueError, match="overlap"):
        edits.preview()


def test_unhashable_metadata_and_repeated_references_use_positions():
    repeated = wy.Unit("same", {"private": []})
    distinct = wy.Unit("same", {"private": []})
    editor = wy.Editor([repeated, distinct, repeated])
    edits = editor.edit()
    with pytest.raises(ValueError, match="position"):
        edits.update(repeated, target="ambiguous")
    edits.update(distinct, target="different")
    edits.update(2, target="last")
    first, second, third = edits.apply()
    assert first is repeated
    assert str(second.target) == "different" and str(third.target) == "last"


def test_ranges_keep_rich_text_and_reject_unsafe_changes():
    text = wy.RichText("a bc d\ufffc", (wy.Placeholder("X"),), (wy.Span(2, 4, "bold"),))
    editor = wy.Editor([wy.Unit(text)])
    edits = editor.edit()
    for hit in editor.search("a|bc", pattern=True):
        edits.replace(hit, hit.text * 2)
    updated = edits.apply()[0].text
    assert updated.text == "aa bcbc d\ufffc"
    assert updated.spans == (wy.Span(3, 7, "bold", text.spans[0].key),)
    assert updated.placeholders == text.placeholders
    with pytest.raises(ValueError, match="placeholder"):
        text.replace_range(5, 7, "new")
    with pytest.raises(ValueError, match="span"):
        text.replace_range(0, 3, "new text")


def test_original_offsets_in_normalized_search():
    editor = wy.Editor([wy.Unit("ＡＢＣ Cafe\u0301")])
    hit = next(editor.search("café", normalize=True, ignore_case=True))
    assert (hit.start, hit.end, hit.text) == (4, 9, "Cafe\u0301")
    with pytest.raises(ValueError, match="empty"):
        list(editor.search("^", pattern=True))


def test_readings_do_not_interrupt_words_and_never_enter_a_translation():
    text = wy.RichText("小鳥遊〘たかなし〙先輩と東京〘とうきょう〙へ。", readings=True)
    editor = wy.Editor([wy.Unit(text, target="小鸟游前辈去东京。")])

    def found(query, **options):
        return [hit.text for hit in editor.search(query, **options)]

    assert found("小鳥遊先輩") == ["小鳥遊〘たかなし〙先輩"]
    assert found("東京") == ["東京"]
    [hit] = editor.search("先輩")
    assert text.text[: hit.start] == hit.before == "小鳥遊〘たかなし〙"
    # A reading can be found by itself, but a match of its word is not reported twice.
    assert found("たかなし") == ["たかなし"]
    assert found("ﾄｳ", normalize=True) == [] and found("とうきょう", normalize=True) == [
        "とうきょう"
    ]
    assert found(r"\w+", pattern=True) == ["小鳥遊〘たかなし〙先輩と東京〘とうきょう〙へ"]
    assert found("〘たか") == ["〘たか"]
    assert len(list(editor.concordance(source="小鳥遊先輩", target="小鸟游"))) == 1
    assert len(list(editor.concordance(source="たかなし"))) == 1
    literal = wy.Editor([wy.Unit("a〘b〙c", target="甲")])
    assert not list(literal.search("ac"))

    edits = editor.edit()
    edits.replace(next(editor.search("东京", side="target")), "东京〘とうきょう〙")
    with pytest.raises(ValueError, match="printed as it is.*unit 0"):
        edits.preview()
    edits = editor.edit()
    edits.update(0, target="小鸟游〘たかなし〙前辈去东京。")
    with pytest.raises(ValueError, match="Leave it out"):
        edits.apply()
    edits = literal.edit()
    edits.update(0, target="甲〘乙〙")  # Without readings these brackets are punctuation.
    assert str(edits.apply()[0].target) == "甲〘乙〙"


def test_complete_translations_place_objects_in_source_order():
    source = wy.RichText(
        "a\ufffcb\ufffc", (wy.Placeholder({"kind": "img"}), wy.Placeholder("1", note=True))
    )
    editor = wy.Editor([wy.Unit(source), wy.Unit(source, target=source)])

    def update(index, target):
        edits = editor.edit()
        edits.update(index, target=target)
        result = edits.apply()[index].target
        assert result is not None
        return result

    both = update(0, "\ufffc甲\ufffc乙")
    assert both.placeholders == source.placeholders and not both.unresolved
    # One character stands for the object that must be kept; the note stays open.
    image = update(1, "甲\ufffc")
    assert image.placeholders == source.placeholders[:1]
    assert image.unresolved == source.placeholders[1:]
    assert update(0, "甲").unresolved == source.placeholders
    with pytest.raises(ValueError, match="Expected 1 or 2 placeholder.*has 0.*unit 1"):
        update(1, "甲")


def test_one_error_lists_every_unit_but_stays_short():
    text = wy.RichText("ab", (), (wy.Span(0, 1, "bold"),))
    editor = wy.Editor([wy.Unit(text, id=f"line-{i}") for i in range(12)])
    edits = editor.edit()
    for hit in editor.search("ab"):
        edits.replace(hit, "c")
    with pytest.raises(ValueError, match="span") as error:
        edits.preview()
    lines = str(error.value).splitlines()
    assert len(lines) == 11 and "line-9" in lines[9] and lines[-1] == "... and 2 more units"
