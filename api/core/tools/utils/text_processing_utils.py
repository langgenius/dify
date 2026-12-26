import re

_CONTENT_PREFIX = re.compile(
    r"""
      (?:\#{1,6}|[>*+])[ \t]+\S                # Markdown heading, quote or list item
    | (?:`{3,}+|~{3,}+)\s*\S                   # A fence can close in another chunk
    | (?P<marker>\*{1,3}+|_{1,3}+|`{1,2}+|~~)  # Paired inline markers
      (?!\s|(?P=marker)).+?(?P=marker)
    | [$.]\d | \.[A-Z]{2}                     # Prices, decimals and acronyms such as .NET
    """,
    re.VERBOSE | re.DOTALL,
)


def remove_leading_symbols(text: str) -> str:
    """Strip leading separator punctuation from a split knowledge chunk.

    Return the input unchanged when a recognized Markdown marker or value
    starts the chunk. Brackets are outside the strip pattern, preserving links.
    """
    if _CONTENT_PREFIX.match(text):
        return text

    # Match Unicode ranges for punctuation and symbols
    # FIXME this pattern is confused quick fix for #11868 maybe refactor it later
    pattern = re.compile(
        r"""
        ^
        (?:
            [\u2000-\u2025]                # General Punctuation: spaces, quotes, dashes
          | [\u2027-\u206F]                # General Punctuation: ellipsis, underscores, etc.
          | [\u2E00-\u2E7F]                # Supplemental Punctuation: medieval, ancient marks
          | [\u3000-\u300F]                # CJK Punctuation: 、。〃「」『》』 (excludes 【】)
          | [\u3012-\u303F]                # CJK Punctuation: 〖〗〔〕〘〙〚〛〜 etc.
          | ["#$%&'()*+,./:;<=>?@^_`~]     # ASCII punctuation (excludes []【】)
        )+
        """,
        re.VERBOSE,
    )
    return re.sub(pattern, "", text)
