"""Read the text of a PDF page with right-to-left lines (Arabic, Hebrew, Persian, ...) in order.

A PDF stores where each glyph is drawn, not the order in which it is read. PDFium guesses that
order, and gets parts of right-to-left lines wrong: "04-1234567" becomes "1234567-04", words can
come out backwards, and the two letters of the lam-alef glyph are swapped. The glyph positions are
reliable, so these lines are rebuilt from them, by reversing what the Unicode Bidirectional
Algorithm did to display the text. Lines without right-to-left letters stay as PDFium returns them.
"""

import re
import unicodedata
from bisect import bisect
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby, pairwise

import pypdfium2
import pypdfium2.raw as pdfium_c

# Hebrew, Arabic, Syriac, Thaana, NKo and related blocks, including presentation forms.
_RTL = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc\U00010800-\U00010fff\U0001e800-\U0001efff]")

_CLOSING_BRACKETS = {"(": ")", "[": "]", "{": "}", "«": "»"}
_MIRRORED_BRACKETS = {**_CLOSING_BRACKETS, **{c: o for o, c in _CLOSING_BRACKETS.items()}}

# A gap wider than this many times the text height separates columns or table cells.
_COLUMN_GAP = 2.0
# A gap wider than this part of the text height separates words, even without a space character.
_WORD_GAP = 0.15


@dataclass
class _Glyph:
    """One drawn glyph, which can stand for several characters."""

    text: str
    left: float
    right: float
    bottom: float
    top: float

    @property
    def center(self) -> float:
        return (self.left + self.right) / 2

    @property
    def width(self) -> float:
        return self.right - self.left

    def distance(self, other: "_Glyph") -> float:
        return abs(self.center - other.center)

    def gap(self, other: "_Glyph") -> float:
        return max(self.left - other.right, other.left - self.right)

    @property
    def is_space(self) -> bool:
        return self.text.isspace()

    @property
    def is_mark(self) -> bool:
        return all(unicodedata.category(char) == "Mn" for char in self.text)


def read_text(text_page: pypdfium2.PdfTextPage) -> str:
    """Return the text of the page, with its right-to-left lines in reading order."""
    text = text_page.get_text_range()
    if not _RTL.search(text):
        return text

    mostly_rtl = _is_mostly_rtl(text)
    lines: list[str] = []
    row: list[_Glyph] = []
    for indexes, line in _lines(text_page):
        glyphs = _glyphs(text_page, indexes) if _is_upright(text_page, indexes) else []
        if row and (not glyphs or not _is_same_line(row, glyphs)):
            lines.append(_read_line(row, mostly_rtl))
            row = []
        if glyphs and (row or _RTL.search(line)):
            row.extend(glyphs)
        else:
            lines.append(line)
    if row:
        lines.append(_read_line(row, mostly_rtl))
    return "\r\n".join(lines)


def _is_same_line(row: list[_Glyph], glyphs: list[_Glyph]) -> bool:
    """Whether `glyphs` go on with the line `row`, which PDFium sometimes ends too early."""
    a, b = _bounds(row), _bounds(glyphs)
    height = min(a.top - a.bottom, b.top - b.bottom)
    overlap = min(a.top, b.top) - max(a.bottom, b.bottom)
    return overlap > height / 2 and a.gap(b) <= _COLUMN_GAP * height


def _bounds(glyphs: list[_Glyph]) -> _Glyph:
    return _Glyph(
        "",
        min(glyph.left for glyph in glyphs),
        max(glyph.right for glyph in glyphs),
        min(glyph.bottom for glyph in glyphs),
        max(glyph.top for glyph in glyphs),
    )


def _lines(text_page: pypdfium2.PdfTextPage) -> Iterator[tuple[list[int], str]]:
    """Generate the character indexes and the text of each line that PDFium found."""
    indexes: list[int] = []
    chars: list[str] = []
    for index in range(text_page.count_chars()):
        char = _char(text_page, index)
        if char == "\n":
            yield indexes, "".join(chars)
            indexes, chars = [], []
        elif char not in ("\r", "\0"):
            indexes.append(index)
            chars.append(char)
    yield indexes, "".join(chars)


def _char(text_page: pypdfium2.PdfTextPage, index: int) -> str:
    code = pdfium_c.FPDFText_GetUnicode(text_page, index)
    # Lone surrogates cannot be encoded, and PDFium returns noncharacters for soft hyphens.
    return "" if 0xD800 <= code <= 0xDFFF or code in (0xFFFE, 0xFFFF) else chr(code)


def _is_upright(text_page: pypdfium2.PdfTextPage, indexes: list[int]) -> bool:
    return all(abs(pdfium_c.FPDFText_GetCharAngle(text_page, index)) < 0.01 for index in indexes)


def _glyphs(text_page: pypdfium2.PdfTextPage, indexes: list[int]) -> list[_Glyph]:
    """Return the glyphs of one line, in PDFium's order."""
    chars = [(_char(text_page, index), text_page.get_charbox(index, loose=True)) for index in indexes]
    # Characters of one glyph share its box.
    groups = [
        ("".join(char for char, _ in group), box)
        for (box, _), group in groupby(chars, key=lambda item: (item[1], item[0].isspace()))
    ]
    glyphs: list[_Glyph] = []
    for i, (text, (left, bottom, right, top)) in enumerate(groups):
        if len(text) > 1 and _RTL.search(text):
            # Where PDFium reversed the glyphs, so that they run to the left, it also reversed the
            # characters inside each of them.
            before, after = groups[max(i - 1, 0)][1], groups[min(i + 1, len(groups) - 1)][1]
            if before[0] >= after[0]:
                text = text[::-1]
        if text:
            # A presentation form is the shape of a letter, not the letter itself.
            text = unicodedata.normalize("NFKC", text) if _RTL.search(text) else text
            glyphs.append(_Glyph(text, left, right, bottom, top))
    return glyphs


def _read_line(glyphs: list[_Glyph], mostly_rtl: bool) -> str:
    height = max(glyph.top - glyph.bottom for glyph in glyphs)
    glyphs = _left_to_right(_with_marks_on_letters(glyphs, height))

    columns: list[list[_Glyph]] = [[]]
    for glyph in glyphs:
        if columns[-1] and glyph.gap(columns[-1][-1]) > _COLUMN_GAP * height:
            columns.append([])
        columns[-1].append(glyph)
    if mostly_rtl:
        columns.reverse()
    return " ".join(_read_column(_with_word_gaps(column, height), mostly_rtl) for column in columns)


def _read_column(glyphs: list[_Glyph], mostly_rtl: bool) -> str:
    text = "".join(glyph.text for glyph in _reading_order(glyphs, mostly_rtl))
    return re.sub(" {2,}", " ", text).strip()


def _with_marks_on_letters(glyphs: list[_Glyph], height: float) -> list[_Glyph]:
    """Put each vowel mark after the letter it is drawn on."""
    result: list[_Glyph] = []
    letters = [i for i, glyph in enumerate(glyphs) if not glyph.is_space and not glyph.is_mark]
    for i, glyph in enumerate(glyphs):
        if not glyph.is_mark or not letters:
            result.append(glyph)
            continue
        # The letter comes just before or just after its mark, unless PDFium moved the mark away.
        next_letter = bisect(letters, i)
        neighbors = [glyphs[n] for n in letters[max(next_letter - 1, 0) : next_letter + 1]]
        letter = min(neighbors, key=glyph.distance)
        if glyph.gap(letter) > height / 4:
            letter = min((glyphs[n] for n in letters), key=glyph.distance)
        letter.text += glyph.text
        # Some PDFs give a letter and its marks a part of the width each.
        letter.left, letter.right = min(letter.left, glyph.left), max(letter.right, glyph.right)
    return result


def _left_to_right(glyphs: list[_Glyph]) -> list[_Glyph]:
    """Sort `glyphs` by position, without the spaces that separate nothing on the page.

    PDFium adds spaces without a width, often in the wrong place, and Word draws a space over the
    full stop that ends a sentence.
    """
    letters = [glyph for glyph in glyphs if not glyph.is_space]
    spaces = [
        space
        for space in glyphs
        if space.is_space
        and space.width
        and not any(
            min(space.right, letter.right) - max(space.left, letter.left) > space.width / 2 for letter in letters
        )
    ]
    return sorted([*letters, *spaces], key=lambda glyph: glyph.center)


def _with_word_gaps(glyphs: list[_Glyph], height: float) -> list[_Glyph]:
    """Add a space wherever a gap separates two words."""
    result = glyphs[:1]
    for before, after in pairwise(glyphs):
        # Digits can be drawn far apart, as each takes the width of the widest one.
        margin = _WORD_GAP * (2 if before.text.isdigit() and after.text.isdigit() else 1)
        if after.left - before.right > margin * height:
            result.append(_Glyph(" ", before.right, after.left, after.bottom, after.top))
        result.append(after)
    return result


def _reading_order(glyphs: list[_Glyph], mostly_rtl: bool) -> list[_Glyph]:
    """Reorder `glyphs`, which run from left to right on the page, as they are read."""
    kinds = _kinds(glyphs)
    strong = [kind for kind in kinds if kind in "LR"]
    # Text with right-to-left letters at both ends is right-to-left. Otherwise the line could have
    # either direction, and the rest of the page decides, unless the line ends on the right like a
    # left-to-right sentence.
    last_char = "".join(glyph.text for glyph in glyphs).rstrip()[-1:]
    is_rtl = {*strong[:1], *strong[-1:]} == {"R"} or (mostly_rtl and last_char not in tuple(".,:;!?"))
    if is_rtl:
        return _reversed_rtl(glyphs, kinds)

    # In a left-to-right line, only the right-to-left phrases are reversed.
    result: list[_Glyph] = []
    i = 0
    while i < len(glyphs):
        end = i + 1
        if kinds[i] == "R":
            for j in range(i + 1, len(glyphs)):
                if kinds[j] == "L":
                    break
                if kinds[j] == "R":
                    end = j + 1
            result.extend(_reversed_rtl(glyphs[i:end], kinds[i:end]))
        else:
            result.append(glyphs[i])
        i = end
    return result


def _reversed_rtl(glyphs: list[_Glyph], kinds: str) -> list[_Glyph]:
    """Reverse `glyphs` but keep the numbers and left-to-right phrases inside them as they are."""
    result: list[_Glyph] = []
    brackets: list[_Glyph] = []
    end = len(glyphs)
    while end > 0:
        start = end - 1
        if kinds[start] in "LN":
            # A phrase goes on over spaces and punctuation, a number alone does not.
            has_letter = kinds[start] == "L"
            for j in range(start - 1, -1, -1):
                if kinds[j] == "R":
                    break
                if kinds[j] == "L":
                    has_letter = True
                if kinds[j] == "L" or (kinds[j] == "N" and (has_letter or j == start - 1)):
                    start = j
        if end - start == 1 and glyphs[start].text in _MIRRORED_BRACKETS:
            brackets.append(glyphs[start])
        result.extend(glyphs[start:end])
        end = start
    _fix_mirrored_brackets(brackets)
    return result


def _fix_mirrored_brackets(brackets: list[_Glyph]) -> None:
    """Swap the brackets of right-to-left text when that is what makes them pair up.

    An opening bracket is drawn as ")" there. Some PDFs give the character that was drawn, others
    the one that was typed, and PDFium mirrors only those it takes for right-to-left text. So as a
    last resort, every second bracket closes the one before it.
    """
    texts = [bracket.text for bracket in brackets]
    mirrored = [_MIRRORED_BRACKETS[text] for text in texts]
    alternating = [
        text if (text in _CLOSING_BRACKETS) == (i % 2 == 0) else _MIRRORED_BRACKETS[text]
        for i, text in enumerate(texts)
    ]
    best = max(texts, mirrored, alternating, key=_count_pairs)
    for bracket, text in zip(brackets, best, strict=True):
        bracket.text = text


def _count_pairs(brackets: list[str]) -> int:
    count = 0
    expected: list[str] = []
    for bracket in brackets:
        if bracket in _CLOSING_BRACKETS:
            expected.append(_CLOSING_BRACKETS[bracket])
        elif expected and expected[-1] == bracket:
            expected.pop()
            count += 1
    return count


def _kinds(glyphs: list[_Glyph]) -> str:
    """One letter per glyph: "L"eft-to-right, "R"ight-to-left, "N"umber or " " for others."""
    classes = [unicodedata.bidirectional(glyph.text[0]) for glyph in glyphs]
    names = {"L": "L", "R": "R", "AL": "R", "EN": "N", "AN": "N"}
    kinds = [names.get(c, " ") for c in classes]
    for i in range(1, len(classes) - 1):
        # The separators in "1,250.50" and "15/01/2026" are part of the number. A hyphen is part of
        # it only in Hebrew: Arabic "04-1234567" is drawn as "1234567-04".
        if (classes[i] == "CS" or (classes[i] == "ES" and "AL" not in classes)) and kinds[i - 1] == kinds[i + 1] == "N":
            kinds[i] = "N"
    # "%" and "$" stay on the side of a number where they are drawn, except that in Arabic, where
    # "15%" is drawn as "%15", one on the left was written after the number.
    for i, c in enumerate(classes):
        if c == "ET" and ("N" in kinds[max(i - 1, 0) : i] or ("AL" not in classes and "N" in kinds[i + 1 : i + 2])):
            kinds[i] = "N"
    return "".join(kinds)


def _is_mostly_rtl(text: str) -> bool:
    ltr_count = sum(unicodedata.bidirectional(char) == "L" for char in text)
    return len(_RTL.findall(text)) > ltr_count
