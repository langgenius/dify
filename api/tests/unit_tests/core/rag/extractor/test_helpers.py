import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from core.rag.extractor import helpers
from core.rag.extractor.helpers import detect_file_encodings


class TestHelpers:
    @pytest.mark.parametrize(("sample_size", "file_size"), [(None, 1_200_000), (4096, 140_000), (4096, 12)])
    def test_detect_file_encodings_bounds_read(self, tmp_path: Path, sample_size: int | None, file_size: int):
        file_path = tmp_path / "sample.txt"
        file_path.write_bytes(b"a" * file_size)
        real_open = open
        reads = []
        byte_counts = []

        def tracked_open(filename, *args, **kwargs):
            stream = real_open(filename, *args, **kwargs)
            if str(filename) == str(file_path):
                real_read = stream.read

                def tracked_read(*read_args, **read_kwargs):
                    data = real_read(*read_args, **read_kwargs)
                    byte_counts.append(len(data))
                    return data

                stream.read = Mock(side_effect=tracked_read)
                reads.append(stream.read)
            return stream

        with patch("builtins.open", side_effect=tracked_open):
            if sample_size is None:
                encodings = detect_file_encodings(str(file_path))
            else:
                encodings = detect_file_encodings(str(file_path), sample_size=sample_size)

        expected_limit = 1024 * 1024 if sample_size is None else sample_size
        assert len(reads) == 1
        reads[0].assert_called_once_with(expected_limit)
        assert byte_counts == [min(file_size, expected_limit)]
        assert encodings[0].encoding == "ascii"

    def test_detect_file_encodings(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w+t", suffix=".txt", delete=False) as temp:
            temp.write("Shared data")
            temp.flush()
            temp_path = temp.name
        try:
            encodings = detect_file_encodings(temp_path)
        finally:
            os.unlink(temp_path)

        assert len(encodings) == 1
        assert encodings[0].encoding in {"utf_8", "ascii"}
        assert encodings[0].confidence == 0.0
        # Assert the language field for full coverage
        assert encodings[0].language is not None

    def test_detect_file_encodings_timeout_does_not_wait_for_detector(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        file_path = tmp_path / "sample.txt"
        file_path.write_bytes(b"sample")
        release = threading.Event()
        detector_returned = threading.Event()
        from_bytes = helpers.charset_normalizer.from_bytes
        workers: list[threading.Thread] = []

        def blocked_from_bytes(data: bytes):
            workers.append(threading.current_thread())
            release.wait(timeout=5)
            detector_returned.set()
            return from_bytes(data)

        monkeypatch.setattr(helpers.charset_normalizer, "from_bytes", blocked_from_bytes)

        try:
            with pytest.raises(TimeoutError, match="Timeout reached while detecting encoding") as exc_info:
                detect_file_encodings(str(file_path), timeout=1)
            assert not detector_returned.is_set()
        finally:
            release.set()

        # The traceback keeps the executor alive, so the idle worker exits only if the executor was shut down.
        assert exc_info.value.__traceback__ is not None
        workers[0].join(timeout=5)
        assert not workers[0].is_alive()

    @pytest.mark.parametrize("no_match", [False, True])
    def test_detect_file_encodings_raises_when_encoding_not_detected(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_match: bool
    ):
        class FakeResult:
            encoding = None
            coherence = 0.0
            language = None

        file_path = tmp_path / "sample.txt"
        file_path.write_bytes(b"sample")
        monkeypatch.setattr(
            helpers.charset_normalizer,
            "from_bytes",
            lambda _: SimpleNamespace(best=lambda: None if no_match else FakeResult()),
        )

        with pytest.raises(RuntimeError, match="Could not detect encoding"):
            detect_file_encodings(str(file_path))
