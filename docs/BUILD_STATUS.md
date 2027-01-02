# Krishna Assistant — Build Status

> Tracks progress through `docs/KRISHNA_BUILD_PLAN.md`. Updated after every phase.

## Current Branch
- Active work branches sequentially (do **not** merge into `main` until user confirms manual tests pass).

## Phase Status

| Phase | Branch | Status | Notes |
| :--- | :--- | :--- | :--- |
| **Setup & Stage 1** | `main` | ✅ Done & merged | Python 3.12, `uv`, Rust/`openjarvis_rust`, Ollama `qwen2.5:1.5b`, `JARVIS_NUM_CTX=4096` |
| **Stage 2 (Voice I/O)** | `main` (`9cd7ee07`) | ✅ Done & merged | `faster-whisper` (`tiny.en`, `cpu`/`int8`), `piper-tts` (`en_US-lessac-medium`), sentence-streaming TTS |
| **Vedic HUD Interface** | `main` (`b8b2c3c9`) | ✅ Done & merged | Cross-fading `Sudarshana Core` / `Vishvarupa Form`, mantra spirals, hands-free voice, offline fonts |
| **Phase 0 (Reliable wake + Voice ID)** | `feature/voice-id` (`3d6b3ab0`) | ⏳ Awaiting manual test | `openWakeWord` (`hey_jarvis`) + `sherpa-onnx` CAM++ ONNX Voice ID + 90s conversation mode + `assistant.name = "Krishna"`. Unit tests pass; real-mic test pending. |
| **Phase 1 (Online brain)** | `feature/online-brain` (`983ad859`) | ✅ Pushed (awaiting manual test) | Encrypted DPAPI key store (`provider_keys.py`), `/v1/providers` + `/v1/providers/chat` with automatic fallback (`gemini-3.8-flash` → `gemini-3.5-flash-lite` → local Ollama). Gemini `3.8-flash` returned HTTP 503 (high demand); `3.5-flash-lite` replied HTTP 200 in 1.84 s (EN + KN). `ProviderSettingsModal` for all 7 providers. |
| **Phase 2 (Kannada & male voice)** | `feature/kannada-voice` (`3b8f71f2`) | ✅ User passed (unmerged) | Gemini, Kannada understanding, and ElevenLabs `eleven_v3` voice passed user tests. Fallback: ElevenLabs → Gemini TTS → text-only (Piper English only). |
| **Phase 3 ("Hey Krishna" KWS)** | `feature/hey-krishna` (`35d10f53`) | ⏸️ Parked / Pending real-voice test | Tuned `sherpa-onnx` KWS (`thr=0.25`, `score=1.8`, `▁K R ISH N A` + `▁K RI SH N A`) + Wake Test Mode added. Passes generated speech (182–219 ms) with 0 false triggers on negatives; real-voice check parked. **`wake_word = "hey_jarvis"` kept active** in `config.toml` so voice remains usable. |
| **Phase 4 (Instant commands)** | `feature/instant-commands` (`46737466`) | ✅ User passed (unmerged) | No-LLM EN+KN commands + redacted action log passed user tests. Awake countdown + sleep-reason logging added. |
| **Phase 5 (Memory & daily use)** | `feature/memory-daily` | ⏳ Built & tested (awaiting manual test) | Local SQLite store (`~/.openjarvis/daily_store.db`), explicit-only memories, notes, reminders (live scheduler + missed-on-restart detection), honest morning brief & "What did I miss?", persona settings (name/tone/length), cloud privacy guard (asks before sending memories/notes to Gemini), `DailyPanel` UI. |
| **Phase 6 (Tools)** | — | ⬜ Pending | Weather, web search, files, clipboard, browser with approval cards, RSS news, study helper/PDF/translate. |
| **Phase 7 (Connections)** | — | ⬜ Pending | Google Calendar, Gmail (read + draft only, send blocked in code), Telegram locked to owner chat ID. |
| **Phase 8 (Finishing)** | — | ⬜ Pending | Health panel, one-click start, start with Windows, mute shortcut, backup, floating Tauri orb & tray. |
| **Phase 9 (Screen help & control)** | — | ⬜ Locked (off) | Do NOT start without explicit user approval. |

## Sync Reminder
Always keep all extras when syncing, then verify/rebuild `openjarvis_rust`:
```powershell
uv sync --extra dev --extra server --extra framework-comparison --extra speech --extra speech-piper --extra speech-wake --extra speech-id
$env:PYO3_USE_ABI3_FORWARD_COMPATIBILITY = "1"
d:\JARVIS\.venv\Scripts\maturin.exe develop --manifest-path d:\JARVIS\rust\crates\openjarvis-python\Cargo.toml
```
