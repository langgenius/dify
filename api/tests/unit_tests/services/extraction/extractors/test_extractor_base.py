import pytest

from services.extraction.extractors.extractor_base import BaseExtractor


class _CallsBaseExtractor(BaseExtractor):
    def extract(self) -> object:
        """Given the declared arguments, call the base stub and propagate NotImplementedError."""
        return BaseExtractor.extract(self)


class TestBaseExtractor:
    def test_extract_default_raises_not_implemented(self) -> None:
        extractor = _CallsBaseExtractor()

        with pytest.raises(NotImplementedError):
            extractor.extract()
