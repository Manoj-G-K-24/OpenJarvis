"""Tests for Phase 2: ONNX speaker verification / Voice ID."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from openjarvis.core.config import JarvisConfig, load_config
from openjarvis.speech.speaker_id import (
    DEFAULT_MODEL_NAME,
    REQUIRED_ENROLL_SAMPLES,
    SpeakerVerifier,
)


def _make_wav(seconds: float = 1.2, sample_rate: int = 16000) -> bytes:
    n = int(seconds * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x01\x00" * n)
    return buf.getvalue()


def test_voice_id_config_defaults_and_override(tmp_path: Path) -> None:
    defaults = JarvisConfig().speech
    assert defaults.voice_id_enabled is False
    assert defaults.voice_id_threshold == 0.65
    assert defaults.voice_id_model == DEFAULT_MODEL_NAME
    assert defaults.voice_id_min_seconds == 0.8
    assert defaults.conversation_timeout_seconds == 90.0

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        "[speech]\nvoice_id_enabled = true\nvoice_id_threshold = 0.58\n"
        "voice_id_min_seconds = 1.0\nconversation_timeout_seconds = 45.0\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert cfg.speech.voice_id_enabled is True
    assert cfg.speech.voice_id_threshold == 0.58
    assert cfg.speech.voice_id_min_seconds == 1.0
    assert cfg.speech.conversation_timeout_seconds == 45.0


def test_enroll_requires_three_samples_and_persists_only_embeddings(
    tmp_path: Path,
) -> None:
    vp = tmp_path / "voiceprint.npz"
    verifier = SpeakerVerifier(voiceprint_path=vp, threshold=0.7, min_seconds=0.8)

    owner_vec = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    with patch.object(verifier, "_compute_embedding", return_value=owner_vec):
        for idx in range(1, REQUIRED_ENROLL_SAMPLES + 1):
            st = verifier.enroll(_make_wav(1.2))
            assert st["sample_count"] == idx
            assert st["enrolled"] is (idx >= REQUIRED_ENROLL_SAMPLES)

    assert vp.is_file()
    data = np.load(str(vp), allow_pickle=False)
    assert set(data.files) == {"embeddings", "mean_embedding"}
    assert data["embeddings"].shape == (3, 4)


def test_verify_matches_owner_and_rejects_other_speaker(tmp_path: Path) -> None:
    vp = tmp_path / "voiceprint.npz"
    verifier = SpeakerVerifier(voiceprint_path=vp, threshold=0.65, min_seconds=0.8)

    owner = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    other = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)

    with patch.object(verifier, "_compute_embedding", return_value=owner):
        for _ in range(3):
            verifier.enroll(_make_wav(1.2))
        ok = verifier.verify(_make_wav(1.2))
        assert ok.verified is True
        assert ok.score == pytest.approx(1.0, abs=1e-3)
        assert ok.reason == "match"

    with patch.object(verifier, "_compute_embedding", return_value=other):
        bad = verifier.verify(_make_wav(1.2))
        assert bad.verified is False
        assert bad.score == pytest.approx(0.0, abs=1e-3)
        assert bad.reason == "voice_mismatch"


def test_verify_rejects_short_clip_by_default(tmp_path: Path) -> None:
    vp = tmp_path / "voiceprint.npz"
    verifier = SpeakerVerifier(voiceprint_path=vp, threshold=0.65, min_seconds=0.8)

    res = verifier.verify(_make_wav(0.3))
    assert res.verified is False
    assert res.reason == "clip_too_short"

    with pytest.raises(ValueError, match="too short"):
        verifier.enroll(_make_wav(0.3))


def test_relearn_and_forget(tmp_path: Path) -> None:
    vp = tmp_path / "voiceprint.npz"
    verifier = SpeakerVerifier(voiceprint_path=vp, threshold=0.65, min_seconds=0.8)

    vec_a = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    vec_b = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)

    with patch.object(verifier, "_compute_embedding", return_value=vec_a):
        for _ in range(3):
            verifier.enroll(_make_wav(1.2))
    assert verifier.is_enrolled is True

    # Re-learn resets to 1 sample with the new voice
    with patch.object(verifier, "_compute_embedding", return_value=vec_b):
        st = verifier.enroll(_make_wav(1.2), reset=True)
        assert st["sample_count"] == 1
        assert st["enrolled"] is False

    # Forget deletes voiceprint file
    forgot = verifier.forget()
    assert forgot["enrolled"] is False
    assert forgot["sample_count"] == 0
    assert not vp.exists()


def test_missing_dependency_reports_clean_error(tmp_path: Path) -> None:
    verifier = SpeakerVerifier(voiceprint_path=tmp_path / "vp.npz")
    with patch(
        "openjarvis.speech.speaker_id._import_sherpa",
        side_effect=RuntimeError("sherpa-onnx is not installed"),
    ):
        assert verifier.health() is False
        assert "not installed" in (verifier.last_error() or "")
