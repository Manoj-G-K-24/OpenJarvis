"""Tests for Phase 1: offline openWakeWord detector and config settings."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from openjarvis.core.config import JarvisConfig, load_config
from openjarvis.speech.wake_word import (
    WakeWordDetector,
    _normalize_wake_word,
)


def _make_wav_bytes(samples: int = 2560, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * samples)
    return buf.getvalue()


def test_wake_word_config_defaults_and_override(tmp_path: Path) -> None:
    defaults = JarvisConfig().speech
    assert defaults.wake_word_enabled is False
    assert defaults.wake_word == "hey_jarvis"
    assert defaults.wake_word_threshold == 0.5

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        '[speech]\nwake_word_enabled = true\nwake_word = "Hey Jarvis"\nwake_word_threshold = 0.65\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert cfg.speech.wake_word_enabled is True
    assert cfg.speech.wake_word == "Hey Jarvis"
    assert cfg.speech.wake_word_threshold == 0.65


def test_normalize_wake_word() -> None:
    assert _normalize_wake_word("Hey Jarvis") == "hey_jarvis"
    assert _normalize_wake_word("hey-jarvis") == "hey_jarvis"
    assert _normalize_wake_word("") == "hey_jarvis"


def test_wake_word_detect_scores_and_resets_on_hit() -> None:
    fake_model = MagicMock()
    fake_model.predict.side_effect = [
        {"hey_jarvis": 0.12},
        {"hey_jarvis": 0.87},
    ]

    detector = WakeWordDetector(wake_word="Hey Jarvis", threshold=0.5)
    detector._model = fake_model

    res = detector.detect(_make_wav_bytes(samples=2560))
    assert res.detected is True
    assert res.wake_word == "hey_jarvis"
    assert res.score == 0.87
    assert res.threshold == 0.5
    fake_model.reset.assert_called_once()


def test_wake_word_detect_below_threshold_does_not_trigger() -> None:
    fake_model = MagicMock()
    fake_model.predict.return_value = {"hey_jarvis": 0.15}

    detector = WakeWordDetector(wake_word="hey_jarvis", threshold=0.5)
    detector._model = fake_model

    res = detector.detect(_make_wav_bytes(samples=2560))
    assert res.detected is False
    assert res.score == 0.15
    fake_model.reset.assert_not_called()


def test_wake_word_detect_empty_audio() -> None:
    detector = WakeWordDetector(wake_word="hey_jarvis", threshold=0.5)
    res = detector.detect(b"")
    assert res.detected is False
    assert res.score == 0.0


def test_wake_word_missing_dependency_reports_clean_error() -> None:
    detector = WakeWordDetector()
    with patch(
        "openjarvis.speech.wake_word._import_openwakeword",
        side_effect=RuntimeError("openwakeword is not installed"),
    ):
        assert detector.health() is False
        assert "not installed" in (detector.last_error() or "")
