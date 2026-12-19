from core.rag.extractor import helpers
from libs import file_encoding


def test_file_encoding_compatibility_exports() -> None:
    assert helpers.FileEncoding is file_encoding.FileEncoding
    assert helpers.detect_file_encodings is file_encoding.detect_file_encodings
