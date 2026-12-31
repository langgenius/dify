"""The PDFs here are real ones, so that the tests cover what PDFium makes of right-to-left text."""

from pathlib import Path

import pypdfium2
import pytest

from core.rag.extractor.pdf_extractor import PdfExtractor
from core.rag.extractor.pdf_rtl import read_text

CHAR_WIDTH = 6
LAM_ALEF = "\ufefb"


def _pdf(*lines: str | list[tuple[int, str]]) -> bytes:
    """A PDF that draws `lines` from left to right, as they look on the page.

    A line can also be a list of parts, each with the column where it starts, in drawing order.
    All characters are `CHAR_WIDTH` wide.
    """
    parts_per_line = [[(0, line)] if isinstance(line, str) else line for line in lines]
    chars = sorted({char for parts in parts_per_line for _, text in parts for char in text})
    codes = {char: code for code, char in enumerate(chars, start=33)}
    content = "BT /F1 10 Tf\n"
    for number, parts in enumerate(parts_per_line):
        for column, text in parts:
            drawn = "".join(f"{codes[char]:02x}" for char in text)
            content += f"1 0 0 1 {50 + column * CHAR_WIDTH} {700 - number * 30} Tm <{drawn}> Tj\n"
    content += "ET"
    meanings = {char: "لا" if char == LAM_ALEF else char for char in chars}
    unicode_map = "".join(f"<{codes[c]:02x}> <{meanings[c].encode('utf-16-be').hex()}>\n" for c in chars)
    unicode_map = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "1 begincodespacerange <00> <ff> endcodespacerange\n"
        f"{len(chars)} beginbfchar\n{unicode_map}endbfchar endcmap end end"
    )
    widths = " ".join(["600"] * len(chars))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R"
        " /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /TrueType /BaseFont /Arial /ToUnicode 6 0 R"
        f" /FirstChar 33 /LastChar {32 + len(chars)} /Widths [{widths}] >>",
        f"<< /Length {len(unicode_map)} >>\nstream\n{unicode_map}\nendstream",
    ]
    data = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n".encode("ascii")
    xref = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    trailer = f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF"
    return data + f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{xref}{trailer}".encode("ascii")


def _read(*lines: str | list[tuple[int, str]]) -> list[str]:
    document = pypdfium2.PdfDocument(_pdf(*lines))
    try:
        return read_text(document[0].get_textpage()).splitlines()
    finally:
        document.close()


@pytest.mark.parametrize(
    ("drawn", "read"),
    [
        pytest.param(".1234567-04 فتاهلا مقر", "رقم الهاتف 04-1234567.", id="phone number"),
        pytest.param("info@a.com ىلإ ةلاسر لسرأ لصاوتلل", "للتواصل أرسل رسالة إلى info@a.com", id="email"),
        pytest.param("تافلملا ةءارقل Microsoft Word جمانرب", "برنامج Microsoft Word لقراءة الملفات", id="english"),
        pytest.param(".7 ةداملا بسح مهرد 1,250.50 غلبت", "تبلغ 1,250.50 درهم حسب المادة 7.", id="numbers"),
        pytest.param("خيراتلا 15/01/2026 موي", "يوم 15/01/2026 التاريخ", id="date"),
        pytest.param("ةميقلا نم %5 ةبسن", "نسبة 5% من القيمة", id="percentage"),
        pytest.param("اضيأ (Word)و (PDF) تافلم", "ملفات (PDF) و(Word) أيضا", id="brackets"),
        pytest.param("ضورق ب" + LAM_ALEF + "طلا", "الطلاب قروض", id="lam-alef"),
        pytest.param("םישדוח 12 רחאל 2026 ראוניב 15-ב ליחתמ", "מתחיל ב-15 בינואר 2026 לאחר 12 חודשים", id="hebrew"),
        pytest.param("The word مالس means peace.", "The word سلام means peace.", id="arabic in english"),
    ],
)
def test_it_reads_right_to_left_text_in_order(drawn: str, read: str) -> None:
    assert _read(drawn) == [read]


def test_it_reads_a_word_that_is_drawn_apart_from_its_line() -> None:
    assert _read([(11, "دقعلا"), (0, "15"), (3, "يف أدبي")]) == ["العقد يبدأ في 15"]


def test_it_ignores_a_space_drawn_over_the_full_stop() -> None:
    assert _read([(1, "دقعلا"), (0, "."), (0, " ")]) == ["العقد."]


def test_it_reads_table_cells_from_right_to_left() -> None:
    assert _read([(30, "موسرلا"), (0, "مايأ 3")]) == ["الرسوم 3 أيام"]


def test_it_leaves_other_text_as_pdfium_returns_it() -> None:
    document = pypdfium2.PdfDocument(_pdf("Total (USD): 1,250.50", "第一章 总则"))
    text_page = document[0].get_textpage()

    assert read_text(text_page) == text_page.get_text_range()
    document.close()


def test_the_extractor_returns_text_in_reading_order(tmp_path: Path) -> None:
    path = tmp_path / "contract.pdf"
    path.write_bytes(_pdf(".1234567-04 فتاهلا مقر"))

    assert PdfExtractor(str(path)).extract()[0].page_content == "رقم الهاتف 04-1234567."
