# Personal Voice Assistant — Project Plan

> Built on top of **OpenJarvis** (`open-jarvis/OpenJarvis`) from fork `Manoj-G-K-24/OpenJarvis`.
> This document reflects the **actual repository layout and code** as inspected during preparation (not only older summary docs).

---

## 1. Environment Snapshot

| Item | Value |
| :--- | :--- |
| **OS** | Windows 11 64-bit (`NT 10.0.26300.0`) |
| **CPU** | 8 logical cores |
| **RAM** | **7.75 GB total** *(tight — keep background apps closed and avoid large models / high `num_ctx`)* |
| **GPU** | **NVIDIA GeForce MX350** (2048 MiB / 2 GB VRAM) |
| **Disk** | `C:\` ~71.7 GB free · `D:\` ~315.9 GB free (`D:\JARVIS`) |
| **Git** | `2.56.1.windows.2` (`origin` → fork, `upstream` → `open-jarvis/OpenJarvis`) |
| **Python** | `3.12.10` (`requires-python = ">=3.11,<3.14"` in `pyproject.toml`) |
| **uv** | `0.13.17` |
| **Rust** | `rustc 1.101.0` / `cargo 1.101.0` *(note: Visual Studio C++ Build Tools are **not** installed yet)* |
| **Node.js** | `v26.15.0` |
| **Ollama** | `0.40.26` *(no model downloaded yet)* |

---

## 2. Keeping Additions Separate from Upstream

To keep `git fetch upstream` / rebases clean:

1. **Configuration & branding**
   - Put the assistant's name and personal settings in **one** config file/setting (e.g. a dedicated `[assistant]` or personal config section loaded from `~/.openjarvis/config.toml` or a local overlay `configs/local/assistant.toml`, gitignored if it contains personal paths/keys).
   - Never hardcode the assistant name across upstream source files. Read it from that single config setting everywhere your UI/voice/prompt layers display or speak it.
2. **Custom code isolation**
   - Prefer creating new modules inside dedicated packages/directories (e.g. `src/openjarvis_local/` or `custom/` for backend extensions, `frontend/src/components/Orb/` or a separate UI workspace for the animated orb) and registering them via OpenJarvis's decorator registries (`@EngineRegistry.register`, `@ToolRegistry.register`, `@AgentRegistry.register`, etc.) rather than editing upstream internals.
   - Keep `upstream` edits minimal and well-isolated on feature branches.
3. **Secrets**
   - Never commit API keys, OAuth tokens, or passwords. Use environment variables or `~/.openjarvis/` (outside the repo).

---

## 3. Architecture (As Found in the Code)

OpenJarvis is built around **five core primitives** connected by a synchronous pub/sub `EventBus` (`src/openjarvis/core/events.py`) and decorator-based typed registries (`src/openjarvis/core/registry.py`):

1. **Intelligence** (`src/openjarvis/intelligence/`) — model catalog (`model_catalog.py`) and metadata.
2. **Engine** (`src/openjarvis/engine/`) — inference backends implementing `InferenceEngine`:
   - `ollama.py` (native HTTP API to Ollama; default `num_ctx` is **16384**, overridable via `JARVIS_NUM_CTX`)
   - `cloud.py` (OpenAI, Anthropic, Google)
   - `litellm.py`, `multi.py`, `openai_compat_engines.py` (vLLM, SGLang, llama.cpp, LM Studio, MLX)
   - `_discovery.py` (auto-discovery and fallback)
3. **Agents** (`src/openjarvis/agents/`) — `SimpleAgent`, `OrchestratorAgent`, `NativeReActAgent`, `NativeOpenHandsAgent`, `OperativeAgent`, `MonitorOperativeAgent`, `RLMAgent`, `OpenHandsAgent`, `ClaudeCodeAgent`.
4. **Memory** (`src/openjarvis/memory/`) — **Note:** differs from older `docs/architecture/overview.md`! The actual package currently contains:
   - `store.py` (`FactStore`, SQLite-backed long-term fact memory)
   - `extractor.py` (`FactExtractor`)
   - `service.py` (`MemoryService`, background worker thread started by `cli/serve.py` and `cli/chat_cmd.py` that performs async LLM fact extraction)
5. **Learning & Traces** (`src/openjarvis/learning/`, `src/openjarvis/traces/`) — trace collection, routing policies, reward functions.

Additional key modules present in the repo:
- **Speech** (`src/openjarvis/speech/`) — already includes STT (`faster_whisper.py`, `openai_whisper.py`, `deepgram.py`), TTS (`kokoro_tts.py`, `cartesia_tts.py`, `elevenlabs_tts.py`, `openai_tts.py`, `tts.py`), microphone/playback helpers (`voice_io.py`), and discovery (`_discovery.py`, `_tts_discovery.py`).
- **CLI** (`src/openjarvis/cli/`) — Click-based CLI including `ask.py`, `chat_cmd.py`, `_voice_chat.py` (pipelined sentence-level TTS + silence-detected mic recording), `serve.py`, `gui_cmd.py`, `doctor_cmd.py`, `model.py`, `memory_cmd.py`.
- **API Server** (`src/openjarvis/server/`) — FastAPI OpenAI-compatible server (`/v1/chat/completions`, `/v1/models`, `/health`).
- **Tools** (`src/openjarvis/tools/`) — 40+ tool modules including `calculator.py`, `web_search.py`, `file_read.py`, `file_write.py`, `shell_exec.py`, `weather.py`, `memory_manage.py`, `text_to_speech.py`, `mcp_adapter.py`.
- **Frontend / Desktop** (`frontend/`, `desktop/`) — React 19 + Vite 8 + Tailwind v4 + Zustand + Motion + Tauri 2 app. Note `frontend/package.json` requires `node >= 22.22`.
- **Rust Workspace** (`rust/crates/`) — 17 crates including `openjarvis-python` (PyO3 extension built via `maturin develop`).

---

## 4. Model Recommendation (For This Hardware)

Hardware constraints: **7.75 GB RAM** and **NVIDIA GeForce MX350 (2 GB VRAM)**.

| Role | Recommended Model | Approx. Size | Why It Fits |
| :--- | :--- | :--- | :--- |
| **Primary local (recommended first)** | `qwen2.5:1.5b` or `llama3.2:1b` | ~1.0–1.3 GB | Fits mostly in 2 GB VRAM / low RAM with fast responses for chat and short voice turns |
| **Slightly smarter local (optional)** | `qwen2.5:3b` or `llama3.2:3b` | ~2.0 GB | Better reasoning/tool use, but will spill partially to system RAM (keep other apps closed) |
| **Too heavy for daily use here** | 7B–8B+ models | 4.7+ GB | Will trigger heavy CPU/swap paging on 7.75 GB RAM and make voice latency unusable |

**Important:** Set `JARVIS_NUM_CTX=2048` (or `4096`) when running Ollama via OpenJarvis — `src/openjarvis/engine/ollama.py` defaults to `JARVIS_NUM_CTX=16384`, which allocates a much larger KV cache than needed on this machine.

> Do **not** pull any model until approved by the user.

---

## 5. Staged Roadmap & Relevant Files

| Stage | Goal | Key Existing Files | Where Your Additions Go | Acceptance Test |
| :--- | :--- | :--- | :--- | :--- |
| **1. Text chat (local)** | Single-turn and interactive text chat backed by Ollama, with assistant name in **one** config setting | `src/openjarvis/cli/ask.py`, `src/openjarvis/cli/chat_cmd.py`, `src/openjarvis/engine/ollama.py`, `src/openjarvis/core/config.py`, `configs/openjarvis/examples/chat-simple.toml` | Personal config TOML (`assistant.name`), env `JARVIS_NUM_CTX=2048` | `jarvis ask "Say hello and state your name"` returns a fast local Ollama response using the configured name |
| **2. Voice I/O** | Local STT (`faster-whisper` tiny.en) + local TTS (`piper` / `en_US-lessac-medium`, Kokoro & cloud intact, no silent cloud fallback) | `src/openjarvis/speech/voice_io.py`, `src/openjarvis/speech/faster_whisper.py`, `src/openjarvis/speech/piper_tts.py`, `src/openjarvis/speech/kokoro_tts.py`, `src/openjarvis/speech/_discovery.py`, `src/openjarvis/speech/_tts_discovery.py`, `src/openjarvis/cli/_voice_chat.py` | Optional `speech-piper` extra + `[assistant].name` wired into `default_system_prompt` | Speak a question into the mic → transcribed text matches → spoken reply plays cleanly with acceptable latency |
| **3. Custom wake word** | Always-on lightweight wake word listener using the configured assistant name | `src/openjarvis/speech/voice_io.py` (mic stream pattern), `src/openjarvis/cli/_voice_chat.py` | Separate module (e.g. `custom/wake_word.py`) using a small local detector (e.g. `openWakeWord` or Porcupine) | Saying the wake word triggers Stage 2 capture; normal background speech does not falsely trigger |
| **4. Local-first + cloud fallback** | Keep Ollama default; fall back to a cloud API only on error / explicit toggle / complex prompt | `src/openjarvis/engine/multi.py`, `src/openjarvis/engine/cloud.py`, `src/openjarvis/engine/_discovery.py`, `src/openjarvis/learning/router.py`, `src/openjarvis/core/credentials.py` | Routing rule + env-based API key config (never committed) | Stop Ollama (or force cloud flag) → query transparently routes to fallback; start Ollama → returns to local |
| **5. Custom interface with animated orb** | Custom UI (idle / listening / thinking / speaking orb states) talking to `jarvis serve` | `src/openjarvis/server/app.py`, `src/openjarvis/server/routes.py`, `frontend/src/App.tsx`, `frontend/src/components/Chat/`, `frontend/src/hooks/` | Dedicated `frontend/src/components/Orb/` (or separate frontend package) consuming `/v1/chat/completions` + state stream | UI renders orb, smoothly transitions Idle → Listening → Thinking → Speaking during a full voice/text turn |
| **6. Voice recognition (speaker ID)** | Verify/identify the speaker before running sensitive actions | `src/openjarvis/speech/voice_io.py`, `src/openjarvis/security/guardrails.py` | Separate module (e.g. `custom/speaker_id.py`) storing only local voiceprint embeddings (gitignored) | Enrolled speaker passes verification; non-enrolled voice is rejected or downgraded to safe mode |
| **7. Memory** | Persistent user facts & preferences + optional doc search | `src/openjarvis/memory/store.py`, `src/openjarvis/memory/extractor.py`, `src/openjarvis/memory/service.py`, `src/openjarvis/tools/memory_manage.py`, `src/openjarvis/cli/memory_cmd.py` | Config tuning for low RAM (batch/defer extraction if needed) + personal memory tests | Tell the assistant a preference → restart process → ask about it → assistant recalls it accurately |
| **8. New tools** | Add custom tools (local actions, reminders, APIs) registered via `@ToolRegistry.register` | `src/openjarvis/tools/_stubs.py`, `src/openjarvis/tools/calculator.py`, `src/openjarvis/tools/weather.py`, `src/openjarvis/tools/mcp_adapter.py`, `src/openjarvis/cli/tool_cmd.py` | New files in `custom/tools/` (registered via registry/entry point) | Unit test for each tool passes + agent invokes it correctly during chat and returns accurate output |

---

## 6. Key Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **Low RAM (7.75 GB) + 2 GB VRAM** | Slow inference, OOM/swapping, especially when running Ollama + Whisper + Kokoro + browser simultaneously | Use 1B–3B quantized Ollama models, `JARVIS_NUM_CTX=2048`, Whisper `tiny`/`base` (`int8`), and load/unload voice models conservatively |
| **Default `JARVIS_NUM_CTX=16384`** | Large KV cache eats RAM/VRAM immediately | Explicitly set `JARVIS_NUM_CTX=2048` (or `4096`) in local run config/environment |
| **Missing Visual Studio C++ Build Tools** | `uv run maturin develop` (building `openjarvis_rust`) will fail on Windows without `link.exe` / MSVC workload | Only install VS Build Tools when needed for Rust-backed features; most Python CLI/server/voice workflows can be evaluated first |
| **Native Windows quirks** | Docs note WSL2 is smoother than native Windows for some packages/services (`espeak-ng` for Kokoro, PortAudio/sounddevice quirks) | Test speech/audio early in Stage 2; consider WSL2 only if a native dependency blocks progress |
| **Background `MemoryService` LLM calls** | Async fact extraction invokes the local model again after replies, adding CPU/RAM load | Keep extraction disabled or tuned with a small model & long timeout on this machine until Stage 7 |
| **Upstream drift / merge conflicts** | Heavy edits to upstream files make `git merge upstream/main` painful | Isolate custom code in separate modules, register via OpenJarvis registries, keep config in one file |
| **Cloud fallback costs & leaked keys** | Accidental paid API charges or committed secrets | Default strictly to local Ollama, require explicit opt-in for paid cloud APIs, keep keys only in env vars / untracked files |

---

## 7. Speech Dependencies & Licenses

Keep all extras in your sync command so later syncs do not remove `speech` or `speech-piper`:

```powershell
uv sync --extra dev --extra server --extra framework-comparison --extra speech --extra speech-piper --extra speech-wake --extra speech-id
```

> **Important (`openjarvis_rust`):** `uv sync` uninstalls the editable `openjarvis-rust` extension because it is built locally via `maturin` and not listed in a default sync group. After any `uv sync`, reinstall it (fast once cached):
>
> ```powershell
> $env:PYO3_USE_ABI3_FORWARD_COMPATIBILITY = "1"
> d:\JARVIS\.venv\Scripts\maturin.exe develop --manifest-path d:\JARVIS\rust\crates\openjarvis-python\Cargo.toml
> ```

| Component | License | Status / Notes |
| :--- | :--- | :--- |
| **`piper-tts`** (PyPI → `OHF-Voice/piper1-gpl`) | **`GPL-3.0-or-later`** (embeds `espeak-ng`, GPL) | Kept as an optional dependency (`speech-piper`). Fine for personal local use; redistributing a bundled app triggers GPL-3.0 terms. |
| **`en_US-lessac-medium`** voice (`rhasspy/piper-voices`) | Model repo: **MIT**; Underlying dataset (`lessac_blizzard2013`): **non-commercial / research use only** | Stored locally in `C:\Users\manoj\.openjarvis\voices\` (never committed). **Must be replaced before any commercial use.** |
| **`openwakeword`** (code, `speech-wake` extra) | **Apache-2.0** | Optional offline ONNX wake-word engine. |
| **`hey_jarvis` + bundled feature extractors** (`melspectrogram`, `embedding_model`) | **CC BY-NC-SA 4.0** *(Non-Commercial, ShareAlike)*; upstream ambiguity on bundled feature extractors | Never committed to the repo. Fine for personal/non-commercial use. **Must be replaced or retrained on permissive data before any commercial use.** |
| **`sherpa-onnx`** (`speech-id` extra) | **Apache-2.0** | Pure ONNX speaker-embedding runtime (no PyTorch). |
| **`3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx`** | Model weights: **Apache-2.0**; trained on **VoxCeleb** dataset | Stored locally in `C:\Users\manoj\.openjarvis\speaker_models\`; voiceprint embedding stored in `C:\Users\manoj\.openjarvis\voiceprint.npz` (never committed). Review VoxCeleb dataset terms before commercial redistribution. |
| **`faster-whisper`** | MIT | Installed via `--extra speech`; uses temporary WAV files that are deleted immediately after transcription. |
