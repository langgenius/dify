import io
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import override

import pytest

from libs import file_encoding
from libs.file_encoding import detect_file_encodings


@pytest.mark.parametrize(("sample_size", "file_size"), [(None, 1_200_000), (4096, 140_000), (4096, 12)])
def test_detect_file_encodings_bounds_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sample_size: int | None, file_size: int
) -> None:
    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(b"a" * file_size)
    reads: list[tuple[int | None, int]] = []

    class TrackedReader(io.BufferedReader):
        @override
        def read(self, size: int | None = -1, /) -> bytes:
            data = super().read(size)
            reads.append((size, len(data)))
            return data

    def tracked_open(path: str, mode: str) -> TrackedReader:
        assert mode == "rb"
        return TrackedReader(io.FileIO(path, mode))

    monkeypatch.setattr(file_encoding, "open", tracked_open, raising=False)
    if sample_size is None:
        encodings = detect_file_encodings(str(file_path))
    else:
        encodings = detect_file_encodings(str(file_path), sample_size=sample_size)

    expected_limit = 1024 * 1024 if sample_size is None else sample_size
    assert reads == [(expected_limit, min(file_size, expected_limit))]
    assert encodings[0].encoding == "ascii"


def test_detect_file_encodings(tmp_path: Path) -> None:
    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(b"Shared data")

    encodings = detect_file_encodings(str(file_path))

    assert len(encodings) == 1
    assert encodings[0].encoding in {"utf_8", "ascii"}
    assert encodings[0].confidence == 0.0
    assert encodings[0].language is not None


def test_detect_file_encodings_timeout_returns_before_running_detector_finishes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    returned = threading.Event()
    caught_errors: list[Exception] = []
    original_from_bytes = file_encoding.charset_normalizer.from_bytes

    def blocked_from_bytes(data: bytes) -> file_encoding.charset_normalizer.CharsetMatches:
        entered.set()
        try:
            if not release.wait(timeout=10):
                raise AssertionError("The test did not release the detector")
            return original_from_bytes(data)
        finally:
            finished.set()

    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(b"sample")
    monkeypatch.setattr(file_encoding.charset_normalizer, "from_bytes", blocked_from_bytes)

    def invoke() -> None:
        try:
            detect_file_encodings(str(file_path), timeout=0.2)
        except Exception as exc:
            caught_errors.append(exc)
        finally:
            returned.set()

    caller = threading.Thread(target=invoke)
    caller.start()
    try:
        assert entered.wait(timeout=3)
        assert returned.wait(timeout=3), "The caller waited for the running detector"
        assert not finished.is_set()
    finally:
        release.set()
        caller.join(timeout=5)

    assert not caller.is_alive()
    assert finished.wait(timeout=3)
    assert len(caught_errors) == 1
    assert isinstance(caught_errors[0], TimeoutError)
    assert "Timeout reached while detecting encoding" in str(caught_errors[0])


def test_detect_file_encodings_propagates_worker_exception(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        detect_file_encodings(str(tmp_path / "missing.txt"))


@pytest.mark.parametrize("no_match", [False, True])
def test_detect_file_encodings_raises_when_encoding_not_detected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_match: bool
) -> None:
    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(b"sample")
    match = SimpleNamespace(encoding=None, coherence=0.0, language=None)
    monkeypatch.setattr(
        file_encoding.charset_normalizer,
        "from_bytes",
        lambda _: SimpleNamespace(best=lambda: None if no_match else match),
    )

    with pytest.raises(RuntimeError, match="Could not detect encoding"):
        detect_file_encodings(str(file_path))
