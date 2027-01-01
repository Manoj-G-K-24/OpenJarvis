"""Unit tests for Phase 3: sherpa-onnx custom keyword spotter ("Hey Krishna")."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from openjarvis.speech.kws_wake import (
    SherpaKwsDetector,
    _ensure_keywords_file,
    _pick_file,
)


def test_pick_file_prefers_int8(tmp_path: Path) -> None:
    (tmp_path / "encoder-epoch-12.onnx").write_bytes(b"fp32")
    int8 = tmp_path / "encoder-epoch-12.int8.onnx"
    int8.write_bytes(b"int8")
    assert _pick_file(tmp_path, "encoder") == int8


def test_ensure_keywords_file_writes_hey_krishna_variants(tmp_path: Path) -> None:
    kw_file = _ensure_keywords_file(tmp_path, "hey_krishna")
    text = kw_file.read_text(encoding="utf-8")
    assert "@HEY_KRISHNA" in text
    assert "@KRISHNA" in text


def test_kws_detect_empty_audio_returns_false(tmp_path: Path) -> None:
    det = SherpaKwsDetector(wake_word="hey_krishna", model_dir=tmp_path)
    res = det.detect(b"")
    assert res.detected is False
    assert res.wake_word == "hey_krishna"


def test_kws_detect_matches_when_spotter_returns_keyword(tmp_path: Path) -> None:
    det = SherpaKwsDetector(wake_word="hey_krishna", model_dir=tmp_path)
    fake_spotter = MagicMock()
    fake_stream = MagicMock()
    fake_spotter.create_stream.return_value = fake_stream
    fake_spotter.is_ready.side_effect = [True, False]
    fake_spotter.get_result.return_value = "HEY_KRISHNA"

    with patch.object(det, "_ensure_spotter", return_value=fake_spotter):
        # 0.2s of silent 16kHz int16 PCM
        pcm = b"\x00\x00" * 3200
        res = det.detect(pcm)

    assert res.detected is True
    assert res.score == 1.0
    assert res.wake_word == "HEY_KRISHNA"
    fake_spotter.reset_stream.assert_called_once_with(fake_stream)
