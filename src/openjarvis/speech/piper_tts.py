"""Piper TTS backend — lightweight local ONNX speech synthesis.

Optional dependency (``uv sync --extra speech-piper``).
Note: ``piper-tts`` on PyPI (``OHF-Voice/piper1-gpl``) is GPL-3.0-or-later.
Individual voice models carry their own dataset licenses — check each voice's
``MODEL_CARD`` before any commercial distribution.

Voice ``.onnx`` + ``.onnx.json`` files are looked up in:
1. ``voices_dir`` passed to the constructor,
2. ``OPENJARVIS_PIPER_VOICES_DIR`` environment variable, or
3. ``<config_dir>/voices`` (e.g. ``~/.openjarvis/voices``).

Audio is generated in memory (``io.BytesIO``) and never saved to disk.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from openjarvis.core.config import get_config_dir
from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

logger = logging.getLogger(__name__)

_DEFAULT_VOICE_ID = "en_US-lessac-medium"


def _default_voices_dir() -> Path:
    env_dir = os.environ.get("OPENJARVIS_PIPER_VOICES_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return get_config_dir() / "voices"


def _import_piper() -> Any:
    try:
        from piper import PiperVoice, SynthesisConfig  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "piper-tts is not installed. "
            "Install with: uv sync --extra speech-piper"
        ) from exc
    return PiperVoice, SynthesisConfig


@TTSRegistry.register("piper")
class PiperTTSBackend(TTSBackend):
    """Lightweight local TTS using Piper (ONNX Runtime, no PyTorch)."""

    backend_id = "piper"

    def __init__(
        self,
        *,
        voices_dir: Optional[str | Path] = None,
        default_voice: str = _DEFAULT_VOICE_ID,
        use_cuda: bool = False,
    ) -> None:
        self._voices_dir = Path(voices_dir).expanduser() if voices_dir else _default_voices_dir()
        self._default_voice = default_voice or _DEFAULT_VOICE_ID
        self._use_cuda = use_cuda
        self._voices: Dict[str, Any] = {}
        self._lock = threading.RLock()

    def _voice_path(self, voice_id: str) -> Path:
        candidate = Path(voice_id)
        if candidate.is_file():
            return candidate
        name = voice_id[:-5] if voice_id.endswith(".onnx") else voice_id
        return self._voices_dir / f"{name}.onnx"

    def _ensure_voice(self, voice_id: str) -> Any:
        with self._lock:
            target = voice_id or self._default_voice
            cached = self._voices.get(target)
            if cached is not None:
                return cached

            model_path = self._voice_path(target)
            if not model_path.is_file():
                raise RuntimeError(
                    f"Piper voice model not found: {model_path}. "
                    f"Place {model_path.name} and {model_path.name}.json in "
                    f"{self._voices_dir}."
                )

            PiperVoice, _ = _import_piper()
            voice = PiperVoice.load(str(model_path), use_cuda=self._use_cuda)
            self._voices[target] = voice
            return voice

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = _DEFAULT_VOICE_ID,
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        if not text or not text.strip():
            return TTSResult(
                audio=b"",
                format=output_format,
                voice_id=voice_id or self._default_voice,
                metadata={"backend": "piper"},
            )

        selected = voice_id or self._default_voice
        voice = self._ensure_voice(selected)
        _, SynthesisConfig = _import_piper()

        # Piper uses length_scale (lower = faster, higher = slower).
        clamped_speed = max(0.25, min(4.0, float(speed)))
        syn_config = SynthesisConfig(length_scale=1.0 / clamped_speed)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            voice.synthesize_wav(text, wf, syn_config=syn_config)

        audio_bytes = buf.getvalue()
        sample_rate = 22050
        duration = 0.0
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                sample_rate = wf.getframerate()
                frames = wf.getnframes()
                duration = frames / float(sample_rate) if sample_rate else 0.0
        except wave.Error:
            pass

        return TTSResult(
            audio=audio_bytes,
            format="wav",
            voice_id=selected,
            sample_rate=sample_rate,
            duration_seconds=duration,
            metadata={"backend": "piper"},
        )

    def available_voices(self) -> List[str]:
        if not self._voices_dir.is_dir():
            return []
        return sorted(p.stem for p in self._voices_dir.glob("*.onnx"))

    def health(self) -> bool:
        try:
            _import_piper()
        except RuntimeError:
            return False
        if self.available_voices():
            return True
        return self._voice_path(self._default_voice).is_file()
