"""Offline custom keyword spotting ("Hey Krishna") using sherpa-onnx KWS.

Optional dependency: ``uv sync --extra speech-id`` (provides ``sherpa-onnx``).
Model directory (outside Git): ``~/.openjarvis/kws_models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01/``

Licence note:
- ``sherpa-onnx`` source code is Apache-2.0.
- The ``sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01`` archive README
  lists Apache-2.0, trained on GigaSpeech (dataset has research/non-commercial
  caveats). Never commit model files to the repo; replace before commercial use.

All audio is processed in memory (16 kHz mono WAV or int16 PCM) and never saved.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.paths import get_config_dir
from openjarvis.speech.wake_word import (
    DEFAULT_THRESHOLD,
    SAMPLE_RATE,
    WakeWordResult,
    _decode_audio_to_int16,
)

logger = logging.getLogger(__name__)

DEFAULT_KWS_MODEL_DIR = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"

# Pre-tokenized BPE entries for "HEY KRISHNA" / "KRISHNA" (verified against tokens.txt & live speech)
DEFAULT_KEYWORDS_LINES = (
    "▁HE Y ▁K RI SH N A @HEY_KRISHNA",
    "▁HE Y ▁K R ISH N A @HEY_KRISHNA",
    "▁K R ISH N A @KRISHNA",
    "▁K RI SH N A @KRISHNA",
)


def _default_kws_dir() -> Path:
    env_dir = os.environ.get("OPENJARVIS_KWS_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return get_config_dir() / "kws_models" / DEFAULT_KWS_MODEL_DIR


def _pick_file(model_dir: Path, prefix: str, suffix: str = ".onnx") -> Optional[Path]:
    # Prefer int8 quantized for lower RAM/CPU on 7.75 GB machines.
    matches = sorted(model_dir.glob(f"{prefix}*{suffix}"))
    for m in matches:
        if "int8" in m.name:
            return m
    return matches[0] if matches else None


def _ensure_keywords_file(model_dir: Path, keyword_phrase: str) -> Path:
    kw_path = model_dir / "custom_keywords.txt"
    clean_phrase = (keyword_phrase or "hey krishna").strip().upper().replace("_", " ")
    if clean_phrase == "HEY KRISHNA":
        content = "\n".join(DEFAULT_KEYWORDS_LINES) + "\n"
    else:
        tag = clean_phrase.replace(" ", "_")
        content = f"{clean_phrase} @{tag}\n"
    if not kw_path.is_file() or kw_path.read_text(encoding="utf-8") != content:
        kw_path.write_text(content, encoding="utf-8")
    return kw_path


class SherpaKwsDetector:
    """In-memory offline keyword spotter backed by sherpa-onnx Zipformer KWS."""

    def __init__(
        self,
        *,
        wake_word: str = "hey_krishna",
        threshold: float = DEFAULT_THRESHOLD,
        model_dir: Optional[str | Path] = None,
    ) -> None:
        self._wake_word = (wake_word or "hey_krishna").strip().lower().replace(" ", "_").replace("-", "_")
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._model_dir = Path(model_dir).expanduser() if model_dir else _default_kws_dir()
        self._spotter: Any = None
        self._last_error: Optional[str] = None
        self._lock = threading.RLock()

    @property
    def wake_word(self) -> str:
        return self._wake_word

    @property
    def threshold(self) -> float:
        return self._threshold

    @property
    def model_dir(self) -> Path:
        return self._model_dir

    def _ensure_spotter(self) -> Any:
        with self._lock:
            if self._spotter is not None:
                return self._spotter
            try:
                import sherpa_onnx  # type: ignore[import-untyped]
            except ImportError as exc:
                self._last_error = "sherpa-onnx is not installed (uv sync --extra speech-id)"
                raise RuntimeError(self._last_error) from exc

            if not self._model_dir.is_dir():
                self._last_error = f"KWS model directory not found: {self._model_dir}"
                raise RuntimeError(self._last_error)

            encoder = _pick_file(self._model_dir, "encoder")
            decoder = _pick_file(self._model_dir, "decoder")
            joiner = _pick_file(self._model_dir, "joiner")
            tokens = self._model_dir / "tokens.txt"
            if not (encoder and decoder and joiner and tokens.is_file()):
                self._last_error = f"Incomplete KWS model files in {self._model_dir}"
                raise RuntimeError(self._last_error)

            kw_file = _ensure_keywords_file(self._model_dir, self._wake_word)
            # Map config threshold (default 0.5) to sherpa-onnx's working range (~0.25 at 0.5).
            kws_thr = max(0.15, min(0.55, 0.5 - (self._threshold * 0.5)))
            try:
                self._spotter = sherpa_onnx.KeywordSpotter(
                    tokens=str(tokens),
                    encoder=str(encoder),
                    decoder=str(decoder),
                    joiner=str(joiner),
                    num_threads=2,
                    max_active_paths=4,
                    keywords_file=str(kw_file),
                    keywords_score=1.8,
                    keywords_threshold=kws_thr,
                    num_trailing_blanks=1,
                    provider="cpu",
                )
            except Exception as exc:
                self._last_error = str(exc)
                raise RuntimeError(f"Failed to load sherpa-onnx KWS spotter: {exc}") from exc
            self._last_error = None
            return self._spotter

    def health(self) -> bool:
        try:
            self._ensure_spotter()
            return True
        except Exception as exc:
            self._last_error = str(exc)
            logger.debug("Sherpa KWS health check failed: %s", exc)
            return False

    def last_error(self) -> Optional[str]:
        return self._last_error

    def detect(self, audio_bytes: bytes, *, reset_on_hit: bool = True) -> WakeWordResult:
        """Score an in-memory 16 kHz mono WAV or int16 PCM buffer for the keyword."""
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

        import numpy as np

        samples = pcm.astype(np.float32) / 32768.0
        with self._lock:
            spotter = self._ensure_spotter()
            stream = spotter.create_stream()
            stream.accept_waveform(SAMPLE_RATE, samples)
            tail = np.zeros(int(SAMPLE_RATE * 0.4), dtype=np.float32)
            stream.accept_waveform(SAMPLE_RATE, tail)
            stream.input_finished()
            hit = ""
            while spotter.is_ready(stream):
                spotter.decode_stream(stream)
                kw = spotter.get_result(stream)
                if kw:
                    hit = str(kw).strip()
                    if reset_on_hit:
                        spotter.reset_stream(stream)
                    break

        detected = bool(hit)
        return WakeWordResult(
            detected=detected,
            wake_word=hit if detected else self._wake_word,
            score=1.0 if detected else 0.0,
            threshold=self._threshold,
        )


__all__ = [
    "DEFAULT_KEYWORDS_LINES",
    "DEFAULT_KWS_MODEL_DIR",
    "SherpaKwsDetector",
]
