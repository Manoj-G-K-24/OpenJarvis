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
| **Phase 0 (Reliable wake + Voice ID)** | `main` (`2e99476f`) | ✅ Merged (`voice_id_enabled = false`) | Conversation mode passed & merged; Voice ID kept OFF (not tested yet). |
| **Phase 1 (Online brain)** | `main` (`2e99476f`) | ✅ Merged | Gemini brain passed & merged. DPAPI encrypted keys, fallback to Ollama. |
| **Phase 2 (Kannada & male voice)** | `main` (`2e99476f`) | ✅ Merged | Kannada understanding + ElevenLabs `eleven_v3` voice passed & merged. |
| **Phase 3 ("Hey Krishna" KWS)** | `main` (`2e99476f`) | ⏸️ Parked (`hey_jarvis` active) | KWS code merged but parked pending real-voice test; `wake_word = "hey_jarvis"` kept active. |
| **Phase 4 (Instant commands)** | `main` (`2e99476f`) | ✅ Merged | No-LLM EN+KN commands + redacted action log passed & merged. |
| **Phase 5 (Memory & daily use)** | `main` (`2e99476f`) | ✅ Merged | Memory, notes, reminders, Kannada memory, brief, persona settings passed & merged. |
| **Phase 6 (Tools)** | `main` | ✅ Merged (browser click/form-fill pending) | Weather (Open-Meteo), web search (DuckDuckGo), RSS news (source-labeled), clipboard, user-chosen folder-restricted files, natural EN/KN browser-open & file routing, Study helper / translate-to-Kannada, UI approval cards (`X-Krishna-UI-Approval: user-click`). Browser clicking and automated form filling recorded as pending. |
| **Phase 7 (Connections)** | `feature/connections` | ⏳ Built & tested (NOT merged) | Google Calendar (`calendar.readonly`), Gmail (read + draft ONLY — all send paths hard-blocked & tested HTTP 403), expired-OAuth reconnect prompt, Telegram DPAPI token + in-app `chat_id` detect/lock (no emails/files/clipboard/approvals over Telegram). `ConnectionsPanel` UI. |
| **Phase 8 (Finishing)** | `feature/finishing` | ⏳ Built & tested (NOT merged) | Health panel (`/v1/finishing/health`), one-click launchers (`scripts/start_krishna.bat`, `scripts/start_krishna_orb.bat`), safe backup (strict allowlist excluding keys/tokens/voiceprints), `Ctrl+Alt+M` mute shortcut, Start with Windows toggle (OFF by default). |
| **Phase 9 (Screen help & control)** | — | ⬜ Locked (off) | Do NOT start without explicit user approval. |

## Sync Reminder
Always keep all extras when syncing, then verify/rebuild `openjarvis_rust`:
```powershell
uv sync --extra dev --extra server --extra framework-comparison --extra speech --extra speech-piper --extra speech-wake --extra speech-id
$env:PYO3_USE_ABI3_FORWARD_COMPATIBILITY = "1"
d:\JARVIS\.venv\Scripts\maturin.exe develop --manifest-path d:\JARVIS\rust\crates\openjarvis-python\Cargo.toml
```
