"""Offline wake-word detection using openWakeWord (ONNX Runtime).

Optional dependency: ``uv sync --extra speech-wake``.

Licence note:
- ``openwakeword`` source code is Apache-2.0.
- The pre-trained ``hey_jarvis`` model weights and bundled feature extractors
  (``melspectrogram``, ``embedding_model``) are CC BY-NC-SA 4.0 (non-commercial,
  share-alike). Never commit model files to the repo, and replace/retrain them
  on permissive data before any commercial use.

All audio is processed in memory (16 kHz mono int16 PCM or WAV) and never saved.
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

from openjarvis.core.config import get_config_dir

logger = logging.getLogger(__name__)

DEFAULT_WAKE_WORD = "hey_jarvis"
DEFAULT_THRESHOLD = 0.5
SAMPLE_RATE = 16000


@dataclass(slots=True)
class WakeWordResult:
    """Result from running wake-word detection on an audio chunk."""

    detected: bool
    wake_word: str
    score: float
    threshold: float


def _default_models_dir() -> Path:
    env_dir = os.environ.get("OPENJARVIS_WAKE_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return get_config_dir() / "wake_models"


def _import_openwakeword() -> Any:
    try:
        from openwakeword.model import Model  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "openwakeword is not installed. "
            "Install with: uv sync --extra speech-wake"
        ) from exc
    return Model


def _decode_audio_to_int16(audio_bytes: bytes) -> Any:
    """Decode WAV bytes (or raw 16 kHz int16 mono PCM) into a numpy int16 array."""
    import numpy as np

    if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            sampwidth = wf.getsampwidth()
            channels = wf.getnchannels()
        if sampwidth != 2:
            raise ValueError(f"Expected 16-bit WAV audio, got {sampwidth * 8}-bit.")
        arr = np.frombuffer(frames, dtype=np.int16)
        if channels > 1:
            arr = arr.reshape(-1, channels)[:, 0]
        return arr

    # Raw 16-bit signed PCM fallback
    even_len = len(audio_bytes) - (len(audio_bytes) % 2)
    return np.frombuffer(audio_bytes[:even_len], dtype=np.int16)


def _normalize_wake_word(name: str) -> str:
    """Normalize config wake word like 'Hey Jarvis' -> 'hey_jarvis'."""
    cleaned = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    return cleaned or DEFAULT_WAKE_WORD


class WakeWordDetector:
    """In-memory offline wake-word detector backed by openWakeWord ONNX."""

    def __init__(
        self,
        *,
        wake_word: str = DEFAULT_WAKE_WORD,
        threshold: float = DEFAULT_THRESHOLD,
        models_dir: Optional[str | Path] = None,
    ) -> None:
        self._wake_word = _normalize_wake_word(wake_word)
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._models_dir = (
            Path(models_dir).expanduser() if models_dir else _default_models_dir()
        )
        self._model: Any = None
        self._last_error: Optional[str] = None
        self._lock = threading.RLock()

    @property
    def wake_word(self) -> str:
        return self._wake_word

    @property
    def threshold(self) -> float:
        return self._threshold

    def _model_arg(self) -> str:
        local_onnx = self._models_dir / f"{self._wake_word}.onnx"
        if local_onnx.is_file():
            return str(local_onnx)
        return self._wake_word

    def _ensure_model(self) -> Any:
        with self._lock:
            if self._model is not None:
                return self._model
            Model = _import_openwakeword()
            target = self._model_arg()
            try:
                self._model = Model(
                    wakeword_models=[target],
                    inference_framework="onnx",
                )
            except Exception as exc:
                self._last_error = str(exc)
                raise RuntimeError(
                    f"Failed to load openWakeWord model {target!r}: {exc}"
                ) from exc
            self._last_error = None
            return self._model

    def health(self) -> bool:
        try:
            self._ensure_model()
            return True
        except Exception as exc:
            self._last_error = str(exc)
            logger.debug("Wake-word health check failed: %s", exc)
            return False

    def last_error(self) -> Optional[str]:
        return self._last_error

    def reset(self) -> None:
        with self._lock:
            if self._model is not None and hasattr(self._model, "reset"):
                self._model.reset()

    def detect(self, audio_bytes: bytes, *, reset_on_hit: bool = True) -> WakeWordResult:
        """Score an in-memory 16 kHz mono WAV or int16 PCM buffer."""
        if not audio_bytes:
            return WakeWordResult(
                detected=False,
                wake_word=self._wake_word,
                score=0.0,
                threshold=self._threshold,
            )

        pcm = _decode_audio_to_int16(audio_bytes)
        if pcm.size == 0:
            return WakeWordResult(
                detected=False,
                wake_word=self._wake_word,
                score=0.0,
                threshold=self._threshold,
            )

        with self._lock:
            model = self._ensure_model()
            # openWakeWord expects 1280-sample (80 ms) frames at 16 kHz.
            frame_size = 1280
            max_score = 0.0
            for start in range(0, pcm.size, frame_size):
                frame = pcm[start : start + frame_size]
                if frame.size < frame_size:
                    break
                preds = model.predict(frame)
                if isinstance(preds, dict):
                    for key, val in preds.items():
                        if self._wake_word in key.lower():
                            max_score = max(max_score, float(val))
                        elif len(preds) == 1:
                            max_score = max(max_score, float(val))
            detected = max_score >= self._threshold
            if detected and reset_on_hit and hasattr(model, "reset"):
                model.reset()

        return WakeWordResult(
            detected=detected,
            wake_word=self._wake_word,
            score=round(max_score, 4),
            threshold=self._threshold,
        )


__all__ = [
    "DEFAULT_THRESHOLD",
    "DEFAULT_WAKE_WORD",
    "SAMPLE_RATE",
    "WakeWordDetector",
    "WakeWordResult",
]
