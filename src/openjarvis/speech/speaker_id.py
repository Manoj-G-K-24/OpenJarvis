"""Offline speaker verification / Voice ID using sherpa-onnx (ONNX Runtime).

Optional dependency: ``uv sync --extra speech-id``.
Zero PyTorch required.

Model: ``3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx`` (Apache-2.0 weights;
trained on VoxCeleb dataset). Downloaded from official k2-fsa/sherpa-onnx
release into ``<config_dir>/speaker_models/`` (never committed).

Privacy:
- Raw audio is processed strictly in memory and never saved to disk.
- Only the normalized speaker embedding vector(s) are stored in
  ``<config_dir>/voiceprint.npz`` (outside Git).
- Very short clips (< ``min_seconds``, default 0.8 s) are rejected by default.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

from openjarvis.core.config import get_config_dir

logger = logging.getLogger(__name__)

DEFAULT_MODEL_NAME = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
DEFAULT_THRESHOLD = 0.65
DEFAULT_MIN_SECONDS = 0.8
REQUIRED_ENROLL_SAMPLES = 3
SAMPLE_RATE = 16000


@dataclass(slots=True)
class SpeakerVerifyResult:
    """Result from verifying an utterance against the enrolled voiceprint."""

    verified: bool
    score: float
    threshold: float
    enrolled: bool
    sample_count: int
    duration_seconds: float
    reason: str = ""


def _default_models_dir() -> Path:
    env_dir = os.environ.get("OPENJARVIS_SPEAKER_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return get_config_dir() / "speaker_models"


def _default_voiceprint_path() -> Path:
    env_path = os.environ.get("OPENJARVIS_VOICEPRINT_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_config_dir() / "voiceprint.npz"


def _import_sherpa() -> Any:
    try:
        import sherpa_onnx  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "sherpa-onnx is not installed. "
            "Install with: uv sync --extra speech-id"
        ) from exc
    return sherpa_onnx


def _decode_wav_to_float32(audio_bytes: bytes) -> tuple[np.ndarray, int, float]:
    """Decode 16-bit mono WAV bytes (or raw 16 kHz int16 PCM) to float32 [-1, 1]."""
    if (
        len(audio_bytes) >= 12
        and audio_bytes[:4] == b"RIFF"
        and audio_bytes[8:12] == b"WAVE"
    ):
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            sr = wf.getframerate()
            sampwidth = wf.getsampwidth()
            channels = wf.getnchannels()
            frames = wf.readframes(wf.getnframes())
        if sampwidth != 2:
            raise ValueError(f"Expected 16-bit WAV audio, got {sampwidth * 8}-bit.")
        arr = np.frombuffer(frames, dtype=np.int16)
        if channels > 1:
            arr = arr.reshape(-1, channels)[:, 0]
    else:
        sr = SAMPLE_RATE
        even_len = len(audio_bytes) - (len(audio_bytes) % 2)
        arr = np.frombuffer(audio_bytes[:even_len], dtype=np.int16)

    samples = arr.astype(np.float32) / 32768.0
    duration = float(samples.size) / float(sr) if sr > 0 else 0.0
    return samples, sr, duration


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return arr
    return arr / norm


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = _l2_normalize(a)
    nb = _l2_normalize(b)
    return float(np.dot(na, nb))


class SpeakerVerifier:
    """Local ONNX speaker verification backed by sherpa-onnx."""

    def __init__(
        self,
        *,
        model_name: str = DEFAULT_MODEL_NAME,
        models_dir: Optional[str | Path] = None,
        voiceprint_path: Optional[str | Path] = None,
        threshold: float = DEFAULT_THRESHOLD,
        min_seconds: float = DEFAULT_MIN_SECONDS,
        required_samples: int = REQUIRED_ENROLL_SAMPLES,
    ) -> None:
        self._model_name = model_name or DEFAULT_MODEL_NAME
        self._models_dir = (
            Path(models_dir).expanduser() if models_dir else _default_models_dir()
        )
        self._voiceprint_path = (
            Path(voiceprint_path).expanduser()
            if voiceprint_path
            else _default_voiceprint_path()
        )
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._min_seconds = max(0.2, float(min_seconds))
        self._required_samples = max(1, int(required_samples))
        self._extractor: Any = None
        self._embeddings: list[np.ndarray] = []
        self._last_error: Optional[str] = None
        self._lock = threading.RLock()
        self._load_voiceprint()

    @property
    def threshold(self) -> float:
        return self._threshold

    @property
    def min_seconds(self) -> float:
        return self._min_seconds

    @property
    def required_samples(self) -> int:
        return self._required_samples

    @property
    def sample_count(self) -> int:
        return len(self._embeddings)

    @property
    def is_enrolled(self) -> bool:
        return len(self._embeddings) >= self._required_samples

    @property
    def model_path(self) -> Path:
        p = Path(self._model_name)
        if p.is_file():
            return p
        return self._models_dir / self._model_name

    def _load_voiceprint(self) -> None:
        if not self._voiceprint_path.is_file():
            self._embeddings = []
            return
        try:
            data = np.load(str(self._voiceprint_path), allow_pickle=False)
            embs = data["embeddings"]
            if embs.ndim == 2 and embs.shape[0] > 0:
                self._embeddings = [_l2_normalize(row) for row in embs]
            else:
                self._embeddings = []
        except Exception as exc:
            logger.warning("Could not load voiceprint %s: %s", self._voiceprint_path, exc)
            self._embeddings = []

    def _save_voiceprint(self) -> None:
        self._voiceprint_path.parent.mkdir(parents=True, exist_ok=True)
        if not self._embeddings:
            if self._voiceprint_path.exists():
                self._voiceprint_path.unlink()
            return
        stacked = np.stack(self._embeddings, axis=0).astype(np.float32)
        mean_vec = _l2_normalize(np.mean(stacked, axis=0))
        np.savez(
            str(self._voiceprint_path),
            embeddings=stacked,
            mean_embedding=mean_vec,
        )

    def _ensure_extractor(self) -> Any:
        with self._lock:
            if self._extractor is not None:
                return self._extractor
            sherpa_onnx = _import_sherpa()
            mp = self.model_path
            if not mp.is_file():
                msg = (
                    f"Speaker ID model not found: {mp}. "
                    f"Place {self._model_name} in {self._models_dir}."
                )
                self._last_error = msg
                raise RuntimeError(msg)
            config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(mp),
                num_threads=1,
                debug=False,
                provider="cpu",
            )
            if not config.validate():
                msg = f"Invalid sherpa-onnx speaker extractor config for {mp}"
                self._last_error = msg
                raise RuntimeError(msg)
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
            self._last_error = None
            return self._extractor

    def health(self) -> bool:
        try:
            self._ensure_extractor()
            return True
        except Exception as exc:
            self._last_error = str(exc)
            logger.debug("Voice ID health check failed: %s", exc)
            return False

    def last_error(self) -> Optional[str]:
        return self._last_error

    def _compute_embedding(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
        extractor = self._ensure_extractor()
        stream = extractor.create_stream()
        stream.accept_waveform(sample_rate, samples.tolist())
        stream.input_finished()
        if not extractor.is_ready(stream):
            raise ValueError("Audio clip too short to extract speaker embedding.")
        raw = extractor.compute(stream)
        return _l2_normalize(np.asarray(raw, dtype=np.float32))

    def enroll(self, audio_bytes: bytes, *, reset: bool = False) -> dict[str, Any]:
        """Add an enrollment sample (embedding only; audio discarded immediately)."""
        samples, sr, duration = _decode_wav_to_float32(audio_bytes)
        if duration < self._min_seconds:
            raise ValueError(
                f"Clip too short ({duration:.2f}s). Speak at least {self._min_seconds:.1f}s."
            )
        emb = self._compute_embedding(samples, sr)
        with self._lock:
            if reset:
                self._embeddings = []
            self._embeddings.append(emb)
            self._save_voiceprint()
            return {
                "enrolled": self.is_enrolled,
                "sample_count": len(self._embeddings),
                "required_samples": self._required_samples,
                "duration_seconds": round(duration, 3),
            }

    def forget(self) -> dict[str, Any]:
        """Delete stored voiceprint embedding."""
        with self._lock:
            self._embeddings = []
            if self._voiceprint_path.exists():
                self._voiceprint_path.unlink()
            return {
                "enrolled": False,
                "sample_count": 0,
                "required_samples": self._required_samples,
            }

    def status(self) -> dict[str, Any]:
        return {
            "enrolled": self.is_enrolled,
            "sample_count": len(self._embeddings),
            "required_samples": self._required_samples,
            "threshold": self._threshold,
            "min_seconds": self._min_seconds,
        }

    def verify(self, audio_bytes: bytes) -> SpeakerVerifyResult:
        """Verify an in-memory utterance against the enrolled voiceprint."""
        if not audio_bytes:
            return SpeakerVerifyResult(
                verified=False,
                score=0.0,
                threshold=self._threshold,
                enrolled=self.is_enrolled,
                sample_count=len(self._embeddings),
                duration_seconds=0.0,
                reason="empty_audio",
            )

        samples, sr, duration = _decode_wav_to_float32(audio_bytes)
        if duration < self._min_seconds:
            return SpeakerVerifyResult(
                verified=False,
                score=0.0,
                threshold=self._threshold,
                enrolled=self.is_enrolled,
                sample_count=len(self._embeddings),
                duration_seconds=round(duration, 3),
                reason="clip_too_short",
            )

        with self._lock:
            if not self.is_enrolled:
                return SpeakerVerifyResult(
                    verified=False,
                    score=0.0,
                    threshold=self._threshold,
                    enrolled=False,
                    sample_count=len(self._embeddings),
                    duration_seconds=round(duration, 3),
                    reason="not_enrolled",
                )

            emb = self._compute_embedding(samples, sr)
            mean_vec = _l2_normalize(
                np.mean(np.stack(self._embeddings, axis=0), axis=0)
            )
            score = _cosine_similarity(emb, mean_vec)
            verified = score >= self._threshold
            return SpeakerVerifyResult(
                verified=verified,
                score=round(score, 4),
                threshold=self._threshold,
                enrolled=True,
                sample_count=len(self._embeddings),
                duration_seconds=round(duration, 3),
                reason="match" if verified else "voice_mismatch",
            )


__all__ = [
    "DEFAULT_MIN_SECONDS",
    "DEFAULT_MODEL_NAME",
    "DEFAULT_THRESHOLD",
    "REQUIRED_ENROLL_SAMPLES",
    "SAMPLE_RATE",
    "SpeakerVerifier",
    "SpeakerVerifyResult",
]
