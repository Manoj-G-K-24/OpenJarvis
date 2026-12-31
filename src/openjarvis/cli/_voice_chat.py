"""Voice input/output helpers for the interactive chat session."""

from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
import time
from collections.abc import Iterator
from typing import Any, Callable, Optional

from rich.markup import escape

logger = logging.getLogger(__name__)

VOICE_EXIT = object()

# Replies are spoken sentence by sentence so playback can start after the
# first chunk is synthesized instead of after the whole reply. Fragments
# shorter than this are merged into the next one ("Sim, senhor." alone would
# add a pause for little gain).
_SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+")
_MIN_SPEECH_CHUNK_CHARS = 20

# Only local backends are warmed up with a real synthesis: for API backends
# it would be a billed request the user never asked for.
_LOCAL_TTS_BACKENDS = frozenset({"kokoro", "piper"})

# Backend selection is shared with the API server and lives in
# openjarvis.speech._tts_discovery. Importing that at module level would pull
# the whole speech stack -- numpy included -- into every `jarvis` invocation,
# which tests/cli/test_cli.py guards against, so these aliases resolve lazily.
_LAZY_TTS_NAMES = {
    "_TTS_BACKEND_ORDER": "TTS_BACKEND_ORDER",
    "_BACKEND_DEFAULT_VOICE": "BACKEND_DEFAULT_VOICE",
}


def __getattr__(name: str) -> Any:
    target = _LAZY_TTS_NAMES.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from openjarvis.speech import _tts_discovery

    return getattr(_tts_discovery, target)


def _terminal_safe_text(value: object) -> str:
    """Remove terminal controls and escape Rich markup from dynamic text."""
    printable = "".join(
        char for char in str(value) if char in ("\n", "\t") or char.isprintable()
    )
    return escape(printable)


class VoiceSession:
    """Cache healthy speech backends for one interactive chat session."""

    def __init__(self, config: object | None = None) -> None:
        self._config = config
        self._stt_resolved = False
        self._stt_backend: Any = None
        self._tts_backend: Any = None
        self._tts_attempted: set[str] = set()
        self._voice_prefs: tuple[str, str, float] | None = None
        self._voice_warned: set[str] = set()
        # Held while a backend is resolved or warmed up, so a turn that starts
        # mid warm-up waits for the loaded model instead of loading a second copy.
        self._stt_lock = threading.RLock()
        self._tts_lock = threading.RLock()
        self._synthesis_lock = threading.Lock()
        self.last_timings: dict[str, float] = {}
        self.turn_eos_time: Optional[float] = None

    def _synthesize(
        self,
        backend: Any,
        text: str,
        synth_kwargs: dict[str, Any],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Any:
        """Serialize generation across replies and cancel work waiting for a slot."""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Speech synthesis cancelled")
            if self._synthesis_lock.acquire(timeout=0.05):
                break
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Speech synthesis cancelled")
            return backend.synthesize(text, **synth_kwargs)
        finally:
            self._synthesis_lock.release()

    def warm_up(self) -> None:
        """Load the STT and TTS models in a background thread.

        Both load lazily on first use, which on CPU adds tens of seconds to
        the first voice turn. Failures are only logged here; the real call
        reports them to the user.
        """
        threading.Thread(target=self._warm_up, name="voice-warmup", daemon=True).start()

    def _warm_up(self) -> None:
        with self._stt_lock:
            try:
                ensure_model = getattr(self.get_stt_backend(), "_ensure_model", None)
                if callable(ensure_model):
                    ensure_model()
            except Exception:
                logger.debug("STT warm-up failed", exc_info=True)
        with self._tts_lock:
            try:
                backend = self.get_tts_backend()
                if getattr(backend, "backend_id", "") in _LOCAL_TTS_BACKENDS:
                    # A short synthesis also loads the language pipeline and
                    # voice tensor, not just the shared model.
                    self._synthesize(backend, "Ok.", self.synth_kwargs_for(backend))
            except Exception:
                logger.debug("TTS warm-up failed", exc_info=True)

    def get_stt_backend(self) -> Any:
        """Resolve and health-check STT once, then reuse the loaded backend."""
        with self._stt_lock:
            if not self._stt_resolved:
                from openjarvis.core.config import load_config
                from openjarvis.speech._discovery import get_speech_backend

                config = self._config if self._config is not None else load_config()
                allow_cloud = bool(
                    getattr(config.speech, "allow_cloud_fallback", False)
                )
                self._stt_backend = get_speech_backend(
                    config, allow_cloud_fallback=allow_cloud
                )
                self._stt_resolved = True
            return self._stt_backend

    def get_stt_language(self) -> Optional[str]:
        """Return the configured ``speech.language``, or None to auto-detect."""
        from openjarvis.core.config import load_config

        config = self._config if self._config is not None else load_config()
        return (getattr(config.speech, "language", "") or "").strip() or None

    def get_silence_seconds(self) -> float:
        """Return the configured ``speech.silence_seconds`` (default 1.5 s)."""
        from openjarvis.core.config import load_config

        config = self._config if self._config is not None else load_config()
        return float(getattr(config.speech, "silence_seconds", 1.5))

    def get_tts_backend(self) -> Any:
        """Return a cached healthy TTS backend, falling through once per key."""
        with self._tts_lock:
            if self._tts_backend is not None:
                return self._tts_backend

            from openjarvis.core.config import load_config
            from openjarvis.speech._tts_discovery import get_tts_backend

            config = self._config if self._config is not None else load_config()
            allow_cloud = bool(getattr(config.speech, "allow_cloud_fallback", False))
            preferred, _, _ = self.get_voice_preferences()
            self._tts_backend = get_tts_backend(
                preferred,
                attempted=self._tts_attempted,
                allow_cloud_fallback=allow_cloud,
            )
            return self._tts_backend

    def synth_kwargs_for(self, backend: Any, console: Any = None) -> dict[str, Any]:
        """Keyword arguments for ``backend.synthesize`` from the voice config."""
        voice_id, speed = self.voice_for_backend(backend, console)
        synth_kwargs: dict[str, Any] = {"output_format": "wav", "speed": speed}
        if voice_id:
            synth_kwargs["voice_id"] = voice_id
        return synth_kwargs

    def get_voice_preferences(self) -> tuple[str, str, float]:
        """Resolve configured (tts_backend, voice_id, speed), cached per session."""
        if self._voice_prefs is None:
            from openjarvis.core.config import load_config
            from openjarvis.speech._tts_discovery import voice_preferences

            config = self._config if self._config is not None else load_config()
            self._voice_prefs = voice_preferences(config)
        return self._voice_prefs

    def voice_for_backend(self, backend: Any, console: Any = None) -> tuple[str, float]:
        """Return the voice ID valid for ``backend``, plus the configured speed.

        Voice IDs are not portable across backends, so the configured
        ``speech.voice_id`` is honored only when ``backend`` is the configured
        ``speech.tts_backend``. Otherwise the fallback backend's own default is
        used and the substitution is reported once per session.
        """
        want_backend, voice_id, speed = self.get_voice_preferences()
        active = getattr(backend, "backend_id", "") or ""
        if active == want_backend:
            return voice_id, speed

        from openjarvis.speech._tts_discovery import default_voice_for

        substitute = default_voice_for(active)
        if console is not None and active not in self._voice_warned:
            self._voice_warned.add(active)
            console.print(
                f"[dim yellow]Voice: {want_backend!r} unavailable — using "
                f"{active!r} with its default voice "
                f"({substitute or 'backend default'}).[/dim yellow]"
            )
        return substitute, speed

    def discard_tts_backend(self) -> None:
        """Forget a backend that failed synthesis and allow the next fallback."""
        self._tts_backend = None


def read_voice_input(console: Any, session: VoiceSession) -> Optional[str] | object:
    """Accept a typed command/message, or record after an empty submission."""
    try:
        typed = input("You> [type, or press Enter to speak] ")
    except (EOFError, KeyboardInterrupt):
        return VOICE_EXIT
    typed = typed.strip()
    return typed if typed else record_voice(console, session)


def record_voice(
    console: Any,
    session: VoiceSession | None = None,
) -> Optional[str] | object:
    """Record from mic, transcribe, and return text or a loop sentinel."""
    from openjarvis.speech.voice_io import record_until_silence

    active_session = session or VoiceSession()
    backend = active_session.get_stt_backend()
    if backend is None:
        console.print(
            "[red]No speech-to-text backend available. "
            "Install the voice dependencies with: "
            "pip install 'OpenJarvis[speech]', or configure a healthy "
            "OpenAI/Deepgram backend.[/red]"
        )
        return VOICE_EXIT

    console.print("[dim cyan]Listening… (speak now, stops on silence)[/dim cyan]")
    silence_wait = active_session.get_silence_seconds()
    active_session.last_timings = {"silence_wait_s": silence_wait}
    active_session.turn_eos_time = None
    try:
        audio_bytes = record_until_silence(silence_seconds=silence_wait)
    except KeyboardInterrupt:
        return VOICE_EXIT
    except Exception as exc:
        # PortAudio failures are regular Exceptions (and can surface as
        # OSError), so report them without letting terminal control sequences
        # through. SystemExit deliberately continues to propagate, while
        # Ctrl-C maps to the chat loop's graceful-exit sentinel above.
        console.print(f"[red]Mic error: {_terminal_safe_text(exc)}[/red]")
        return VOICE_EXIT

    # Approximate end-of-speech reference: when recording finished after silence wait.
    active_session.turn_eos_time = time.perf_counter() - silence_wait
    console.print("[dim]Transcribing…[/dim]")
    t_stt0 = time.perf_counter()
    try:
        result = backend.transcribe(
            audio_bytes, format="wav", language=active_session.get_stt_language()
        )
        active_session.last_timings["stt_s"] = time.perf_counter() - t_stt0
        text = result.text.strip()
        if text:
            console.print(f"[bold]You (voice):[/bold] {_terminal_safe_text(text)}")
            return text
        console.print("[dim]Nothing heard — try again.[/dim]")
        return None
    except Exception as exc:
        console.print(f"[red]Transcription error: {_terminal_safe_text(exc)}[/red]")
        return None


def speak(text: str, console: Any, session: VoiceSession | None = None) -> None:
    """Synthesize and play text, reusing a healthy backend for the session."""
    from openjarvis.speech.voice_io import play_wav

    active_session = session or VoiceSession()

    # Resolved before the loop: a bad config value must surface as a config
    # error, not be swallowed by the per-backend fallback handler below.
    try:
        active_session.get_voice_preferences()
    except Exception as exc:
        console.print(f"[red]Invalid speech config: {_terminal_safe_text(exc)}[/red]")
        return

    chunks = _split_for_speech(text)
    while (backend := active_session.get_tts_backend()) is not None:
        try:
            synth_kwargs = active_session.synth_kwargs_for(backend, console)
            # Only the first chunk decides whether this backend works; once it
            # is playing, falling back would restart the reply from the top.
            first = active_session._synthesize(backend, chunks[0], synth_kwargs)
        except Exception as exc:
            console.print(
                f"[dim yellow]Voice backend "
                f"{getattr(backend, 'backend_id', '?')!r} failed: "
                f"{_terminal_safe_text(exc)}[/dim yellow]"
            )
            active_session.discard_tts_backend()
            continue
        _play_pipelined(
            backend, first, chunks[1:], synth_kwargs, console, play_wav, active_session
        )
        return

    console.print(
        "[dim yellow]No local TTS backend available (cloud fallback is disabled). "
        "Install Piper with: uv sync --extra speech-piper (or Kokoro with: "
        "pip install kokoro), or set speech.allow_cloud_fallback = true in "
        "config.toml.[/dim yellow]"
    )


def _split_for_speech(text: str) -> list[str]:
    """Split a reply into sentence-sized chunks for incremental playback."""
    chunks: list[str] = []
    pending = ""
    for sentence in _SENTENCE_BREAK.split(text.strip()):
        pending = f"{pending} {sentence}".strip()
        if len(pending) >= _MIN_SPEECH_CHUNK_CHARS:
            chunks.append(pending)
            pending = ""
    if pending:
        chunks.append(pending)
    return chunks or [text]


def _play_pipelined(
    backend: Any,
    first: Any,
    rest: list[str],
    synth_kwargs: dict[str, Any],
    console: Any,
    play_wav: Any,
    session: VoiceSession,
) -> None:
    """Play ``first`` while prefetching at most one subsequent chunk.

    Cancellation prevents further synthesis. An already-running synchronous
    backend call may finish, so joining it on interruption is time-bounded.
    """
    results: queue.Queue[Any] = queue.Queue(maxsize=1)
    stop = threading.Event()
    finished = threading.Event()
    slots = threading.Semaphore(1)

    def synthesize_rest() -> None:
        try:
            for chunk in rest:
                while not stop.is_set():
                    if slots.acquire(timeout=0.05):
                        break
                else:
                    return
                if stop.is_set():
                    return
                try:
                    result = session._synthesize(
                        backend, chunk, synth_kwargs, cancel_event=stop
                    )
                except Exception as exc:
                    if not stop.is_set():
                        results.put(exc)
                    return
                if stop.is_set():
                    return
                # A slot is released only when the player consumes a result.
                results.put(result)
        finally:
            finished.set()

    producer = None
    if rest:
        producer = threading.Thread(
            target=synthesize_rest, name="voice-tts", daemon=True
        )
        producer.start()

    try:
        result = first
        for remaining in range(len(rest), -1, -1):
            if isinstance(result, Exception):
                console.print(
                    f"[dim yellow]Voice playback stopped: "
                    f"{_terminal_safe_text(result)}[/dim yellow]"
                )
                return
            if result.audio:
                play_wav(result.audio, sample_rate=result.sample_rate)
            if remaining:
                while True:
                    try:
                        result = results.get(timeout=0.05)
                    except queue.Empty:
                        if finished.is_set() and results.empty():
                            raise RuntimeError(
                                "Speech synthesis ended before the next audio chunk"
                            ) from None
                    else:
                        slots.release()
                        break
    except Exception as exc:
        console.print(
            "[dim yellow]Voice playback failed: "
            f"{_terminal_safe_text(exc)}[/dim yellow]"
        )
    finally:
        stop.set()
        slots.release()
        if producer is not None:
            producer.join(timeout=0.25)


def stream_engine_tokens(
    engine: Any,
    messages: Any,
    *,
    model: str,
    **kwargs: Any,
) -> Iterator[str]:
    """Bridge async ``engine.stream(...)`` into a synchronous token iterator."""
    out: queue.Queue[Any] = queue.Queue()
    sentinel = object()

    def _runner() -> None:
        async def _consume() -> None:
            async for chunk in engine.stream(messages, model=model, **kwargs):
                if chunk:
                    out.put(chunk)

        try:
            asyncio.run(_consume())
        except BaseException as exc:  # propagate to caller thread
            out.put(exc)
        finally:
            out.put(sentinel)

    thread = threading.Thread(target=_runner, name="llm-stream", daemon=True)
    thread.start()
    try:
        while True:
            item = out.get()
            if item is sentinel:
                break
            if isinstance(item, BaseException):
                raise item
            yield str(item)
    finally:
        thread.join(timeout=1.0)


def speak_stream(
    token_iter: Iterator[str],
    console: Any,
    session: VoiceSession | None = None,
    *,
    play_fn: Optional[Callable[..., Any]] = None,
) -> str:
    """Consume streamed LLM tokens and synthesize/play each sentence immediately.

    Returns the full accumulated response text. Records ``first_sentence_s``
    and ``first_audio_s`` on ``session.last_timings`` measured from
    ``session.turn_eos_time`` (or from the start of this call if typed).
    """
    from openjarvis.speech.voice_io import play_wav

    active_session = session or VoiceSession()
    player = play_fn or play_wav
    t_ref = (
        active_session.turn_eos_time
        if active_session.turn_eos_time is not None
        else time.perf_counter()
    )

    try:
        active_session.get_voice_preferences()
    except Exception as exc:
        console.print(f"[red]Invalid speech config: {_terminal_safe_text(exc)}[/red]")
        return "".join(token_iter)

    backend = active_session.get_tts_backend()
    if backend is None:
        console.print(
            "[dim yellow]No local TTS backend available (cloud fallback is disabled). "
            "Install Piper with: uv sync --extra speech-piper (or Kokoro with: "
            "pip install kokoro), or set speech.allow_cloud_fallback = true in "
            "config.toml.[/dim yellow]"
        )
        return "".join(token_iter)

    synth_kwargs = active_session.synth_kwargs_for(backend, console)
    sentence_q: queue.Queue[Optional[str]] = queue.Queue()
    audio_q: queue.Queue[Any] = queue.Queue(maxsize=2)
    stop = threading.Event()
    first_sentence_recorded = False
    first_audio_recorded = False

    def _tts_worker() -> None:
        try:
            while not stop.is_set():
                try:
                    sentence = sentence_q.get(timeout=0.05)
                except queue.Empty:
                    continue
                if sentence is None:
                    return
                try:
                    result = active_session._synthesize(
                        backend, sentence, synth_kwargs, cancel_event=stop
                    )
                    if not stop.is_set():
                        audio_q.put(result)
                except Exception as exc:
                    if not stop.is_set():
                        audio_q.put(exc)
                    return
        finally:
            audio_q.put(None)

    def _play_worker() -> None:
        nonlocal first_audio_recorded
        while True:
            item = audio_q.get()
            if item is None:
                return
            if isinstance(item, Exception):
                console.print(
                    f"[dim yellow]Voice playback stopped: "
                    f"{_terminal_safe_text(item)}[/dim yellow]"
                )
                return
            if item.audio:
                if not first_audio_recorded:
                    active_session.last_timings["first_audio_s"] = (
                        time.perf_counter() - t_ref
                    )
                    first_audio_recorded = True
                try:
                    player(item.audio, sample_rate=item.sample_rate)
                except Exception as exc:
                    console.print(
                        "[dim yellow]Voice playback failed: "
                        f"{_terminal_safe_text(exc)}[/dim yellow]"
                    )
                    return

    def _enqueue_sentence(text: str) -> None:
        nonlocal first_sentence_recorded
        cleaned = text.strip()
        if not cleaned:
            return
        if not first_sentence_recorded:
            active_session.last_timings["first_sentence_s"] = (
                time.perf_counter() - t_ref
            )
            first_sentence_recorded = True
        sentence_q.put(cleaned)

    tts_thread = threading.Thread(target=_tts_worker, name="voice-tts-stream", daemon=True)
    play_thread = threading.Thread(target=_play_worker, name="voice-play-stream", daemon=True)
    tts_thread.start()
    play_thread.start()

    full_parts: list[str] = []
    pending = ""
    short_prefix = ""
    try:
        for token in token_iter:
            full_parts.append(token)
            pending += token
            # Flush every complete sentence once it has enough characters.
            parts = _SENTENCE_BREAK.split(pending)
            if len(parts) > 1:
                for completed in parts[:-1]:
                    candidate = f"{short_prefix} {completed}".strip()
                    if len(candidate) >= _MIN_SPEECH_CHUNK_CHARS:
                        _enqueue_sentence(candidate)
                        short_prefix = ""
                    else:
                        short_prefix = candidate
                pending = parts[-1]
        tail = f"{short_prefix} {pending}".strip()
        if tail:
            _enqueue_sentence(tail)
    finally:
        sentence_q.put(None)
        tts_thread.join()
        play_thread.join()
        stop.set()

    return "".join(full_parts)


__all__ = [
    "VOICE_EXIT",
    "VoiceSession",
    "read_voice_input",
    "record_voice",
    "speak",
    "speak_stream",
    "stream_engine_tokens",
]
