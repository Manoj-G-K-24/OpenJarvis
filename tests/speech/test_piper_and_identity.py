"""Tests for Stage 2: Piper TTS backend, local-only fallback, and assistant name."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from openjarvis.core.config import JarvisConfig, load_config
from openjarvis.core.registry import TTSRegistry
from openjarvis.speech import _discovery, _tts_discovery
from openjarvis.speech.piper_tts import PiperTTSBackend


def _make_dummy_wav_bytes(sample_rate: int = 22050, frames: int = 2205) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


def test_piper_registered() -> None:
    import importlib

    import openjarvis.speech.piper_tts as piper_mod

    importlib.reload(piper_mod)
    assert TTSRegistry.contains("piper")


def test_piper_available_voices(tmp_path: Path) -> None:
    (tmp_path / "en_US-lessac-medium.onnx").write_bytes(b"fake")
    (tmp_path / "en_US-lessac-medium.onnx.json").write_text("{}")
    backend = PiperTTSBackend(voices_dir=tmp_path)
    assert backend.available_voices() == ["en_US-lessac-medium"]


def test_piper_synthesize_in_memory(tmp_path: Path) -> None:
    model_file = tmp_path / "en_US-lessac-medium.onnx"
    model_file.write_bytes(b"fake")

    fake_voice = MagicMock()

    def _write_wav(text: str, wf: wave.Wave_write, syn_config=None) -> None:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(b"\x00\x00" * 2205)

    fake_voice.synthesize_wav.side_effect = _write_wav

    fake_piper_cls = MagicMock()
    fake_piper_cls.load.return_value = fake_voice
    fake_syn_cfg = MagicMock()

    backend = PiperTTSBackend(voices_dir=tmp_path)
    with patch(
        "openjarvis.speech.piper_tts._import_piper",
        return_value=(fake_piper_cls, fake_syn_cfg),
    ):
        result = backend.synthesize("Hello", voice_id="en_US-lessac-medium", speed=1.2)

    assert result.format == "wav"
    assert result.sample_rate == 22050
    assert result.duration_seconds > 0
    assert result.metadata["backend"] == "piper"
    assert result.audio.startswith(b"RIFF")
    fake_syn_cfg.assert_called_once()


def test_tts_no_cloud_fallback() -> None:
    created: list[str] = []

    class _UnavailableLocal:
        def health(self) -> bool:
            return False

    class _Cloud:
        def health(self) -> bool:
            created.append("cloud")
            return True

    def _fake_get(key: str):
        if key in _tts_discovery.CLOUD_TTS_BACKENDS:
            return _Cloud
        return _UnavailableLocal

    with patch.object(TTSRegistry, "contains", return_value=True), patch.object(
        TTSRegistry, "get", side_effect=_fake_get
    ):
        res = _tts_discovery.get_tts_backend("piper", allow_cloud_fallback=False)

    assert res is None
    assert created == []


def test_stt_no_cloud_fallback() -> None:
    cfg = JarvisConfig()
    cfg.speech.backend = "auto"
    cfg.speech.allow_cloud_fallback = False

    attempted: list[str] = []

    def _fake_create(key: str, _cfg: JarvisConfig):
        attempted.append(key)
        return None

    with patch.object(_discovery, "_create_backend", side_effect=_fake_create):
        res = _discovery.get_speech_backend(cfg, allow_cloud_fallback=False)

    assert res is None
    assert attempted == ["faster-whisper"]


def test_assistant_name_propagates_to_default_system_prompt(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('[assistant]\nname = "Aether"\n', encoding="utf-8")

    cfg = load_config(cfg_file)
    assert cfg.assistant.name == "Aether"
    assert "You are Aether" in cfg.agent.default_system_prompt
    assert "identify yourself as Aether" in cfg.agent.default_system_prompt
    assert "OpenJarvis" not in cfg.agent.default_system_prompt


def test_assistant_name_does_not_override_explicit_default_prompt(
    tmp_path: Path,
) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        '[assistant]\nname = "Aether"\n\n'
        '[agent]\ndefault_system_prompt = "Custom OpenJarvis prompt."\n',
        encoding="utf-8",
    )

    cfg = load_config(cfg_file)
    assert cfg.agent.default_system_prompt == "Custom OpenJarvis prompt."


def test_piper_in_local_warmup_backends() -> None:
    from openjarvis.cli._voice_chat import _LOCAL_TTS_BACKENDS

    assert "piper" in _LOCAL_TTS_BACKENDS


def test_silence_seconds_config_and_default(tmp_path: Path) -> None:
    assert JarvisConfig().speech.silence_seconds == 1.5

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text("[speech]\nsilence_seconds = 1.0\n", encoding="utf-8")
    cfg = load_config(cfg_file)
    assert cfg.speech.silence_seconds == 1.0

    from openjarvis.cli._voice_chat import VoiceSession

    assert VoiceSession(cfg).get_silence_seconds() == 1.0


def test_faster_whisper_uses_beam_size_1_and_vad(tmp_path: Path) -> None:
    from openjarvis.speech.faster_whisper import FasterWhisperBackend

    recorded_kwargs: dict = {}

    class _FakeModel:
        def transcribe(self, path: str, **kwargs):
            recorded_kwargs.update(kwargs)
            return [], MagicMock(language="en", language_probability=0.99, duration=0.5)

    backend = FasterWhisperBackend(
        model_size="tiny.en",
        device="cpu",
        compute_type="int8",
        beam_size=1,
        vad_filter=True,
    )
    backend._model = _FakeModel()
    backend.transcribe(_make_dummy_wav_bytes(), format="wav", language="en")

    assert recorded_kwargs.get("beam_size") == 1
    assert recorded_kwargs.get("vad_filter") is True


def test_speak_stream_sends_first_sentence_before_stream_ends() -> None:
    import threading
    import time

    from rich.console import Console

    from openjarvis.cli._voice_chat import VoiceSession, speak_stream

    events: list[str] = []
    first_synth_done = threading.Event()

    class _FakeTTS:
        backend_id = "piper"

        def synthesize(self, text: str, **kwargs):
            events.append(f"synth:{text}")
            if not first_synth_done.is_set():
                first_synth_done.set()
            return MagicMock(audio=b"RIFFfake", sample_rate=22050)

    def _fake_tokens():
        yield "Hello there, this is the first complete sentence. "
        # Wait briefly so the TTS worker processes sentence 1 before sentence 2 arrives.
        first_synth_done.wait(timeout=2.0)
        events.append("token:sentence2")
        time.sleep(0.02)
        yield "And here is the second sentence."

    cfg = JarvisConfig()
    cfg.speech.tts_backend = "piper"
    cfg.speech.voice_id = "en_US-lessac-medium"
    session = VoiceSession(cfg)
    session._tts_backend = _FakeTTS()

    played: list[bytes] = []
    full = speak_stream(
        _fake_tokens(),
        Console(quiet=True),
        session,
        play_fn=lambda audio, sample_rate=22050: played.append(audio),
    )

    assert full == (
        "Hello there, this is the first complete sentence. "
        "And here is the second sentence."
    )
    assert events[0] == "synth:Hello there, this is the first complete sentence."
    assert events[1] == "token:sentence2"
    assert events[2] == "synth:And here is the second sentence."
    assert len(played) == 2
    assert "first_sentence_s" in session.last_timings
    assert "first_audio_s" in session.last_timings
