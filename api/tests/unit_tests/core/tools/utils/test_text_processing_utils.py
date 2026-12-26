import pytest

from core.tools.utils.text_processing_utils import remove_leading_symbols


@pytest.mark.parametrize(
    ("input_text", "expected_output"),
    [
        ("...Hello, World!", "Hello, World!"),
        (".First sentence", "First sentence"),
        ("。测试中文标点", "测试中文标点"),
        # Note: ! is not in the removal pattern, only @# are removed, leaving "!Test symbols"
        # The pattern intentionally excludes ! as per #11868 fix
        ("@#Test symbols", "Test symbols"),
        ("Hello, World!", "Hello, World!"),
        ("", ""),
        ("   ", "   "),
        ("【测试】", "【测试】"),
        # Markdown link preservation - should be preserved if text starts with a markdown link
        ("[Google](https://google.com) is a search engine", "[Google](https://google.com) is a search engine"),
        ("[Example](http://example.com) some text", "[Example](http://example.com) some text"),
        # Remove stray symbols before a Markdown link but keep its opening bracket.
        ("@[Test](https://example.com)", "[Test](https://example.com)"),
        ("~~标题~~", "~~标题~~"),
        ('""quoted', "quoted"),
        ("''test", "test"),
        ("##话题", "话题"),
        ("$$价格", "价格"),
        ("%%百分比", "百分比"),
        ("&&与逻辑", "与逻辑"),
        ("((括号))", "括号))"),
        ("**强调**", "**强调**"),
        ("++自增", "自增"),
        (",,逗号", "逗号"),
        ("..省略", "省略"),
        ("//注释", "注释"),
        ("::范围", "范围"),
        (";;分号", "分号"),
        ("<<左移", "左移"),
        ("==等于", "等于"),
        (">>右移", "右移"),
        ("??疑问", "疑问"),
        ("@@提及", "提及"),
        ("^^上标", "上标"),
        ("__下划线", "下划线"),
        ("``代码", "代码"),
        ("~~删除线", "删除线"),
        ("　全角空格开头", "全角空格开头"),
        ("、顿号开头", "顿号开头"),
        ("。句号开头", "句号开头"),
        ("「引号」测试", "引号」测试"),
        ("『书名号』", "书名号』"),
        ("【保留】测试", "【保留】测试"),
        ("〖括号〗测试", "括号〗测试"),
        ("〔括号〕测试", "括号〕测试"),
        ("~~【保留】~~", "~~【保留】~~"),
        ('"[公告]"', '[公告]"'),
        ("[公告] 更新", "[公告] 更新"),
        ("【通知】重要", "【通知】重要"),
        ("[[嵌套]]", "[[嵌套]]"),
        ("【【嵌套】】", "【【嵌套】】"),
        ("[【混合】]", "[【混合】]"),
        ("normal text", "normal text"),
        ("123数字", "123数字"),
        ("中文开头", "中文开头"),
        ("alpha", "alpha"),
        ("~", ""),
        ("【", "【"),
        ("[", "["),
        ("~~~", ""),
        ("~~~~~", ""),
        ("*******", ""),
        ("**unmatched", "unmatched"),
        ("**partial*", "partial*"),
        ("【【【", "【【【"),
        ("\t制表符", "\t制表符"),
        ("\n换行", "\n换行"),
        # Every ASCII symbol in the removal pattern, as one run
        ("\"#$%&'()*+,./:;<=>?@^_`~tail", "tail"),
        ("、。ItemList", "ItemList"),
        ("\u201cquoted\u201d", "quoted\u201d"),
        ("—–dash", "dash"),
        # Symbols that the pattern leaves out
        ("!exclamation-kept", "!exclamation-kept"),
        ("-hyphen-kept", "-hyphen-kept"),
        ("…ellipsis-kept", "…ellipsis-kept"),
        ("[label](https://example.com)", "[label](https://example.com)"),
        ("[label](https://example.com/a(b))", "[label](https://example.com/a(b))"),
        # Only http(s) links match the preserve pattern; this one is kept because "[" is never removed
        ("[label](ftp://example.com)", "[label](ftp://example.com)"),
    ],
)
def test_remove_leading_symbols(input_text: str, expected_output: str) -> None:
    assert remove_leading_symbols(input_text) == expected_output


@pytest.mark.parametrize(
    "text",
    [
        "**Warning**: do not delete",
        "***bold italic***",
        "**two\nlines**",
        "_emphasis_ and text",
        "__important__",
        "~~old~~ new",
        "`pip install dify` first",
        "``a ` b``",
        "```python\nprint(1)\n```",
        "~~~python\nprint(1)\n~~~",
        "## Heading",
        "> A quote",
        "* First item",
        "+ Second item",
        "$100 per seat",
        ".5 seconds",
        ".NET is a framework",
    ],
)
def test_remove_leading_symbols_keeps_meaningful_prefixes(text: str) -> None:
    """A chunk that starts with Markdown or a prefixed value must keep its opening characters."""
    assert remove_leading_symbols(text) == text
