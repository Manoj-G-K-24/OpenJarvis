<div align="center">
  <img alt="OpenJarvis" src="assets/OpenJarvis_Horizontal_Logo.png" width="380">

  <h1>Personal Voice Assistant (OpenJarvis Fork)</h1>
  <p><i>Local-first, privacy-focused personal voice &amp; chat assistant with English and Kannada support, built on top of Stanford's OpenJarvis.</i></p>
  <p><b>Notice:</b> This is an independent personal fork and is <b>not affiliated with or endorsed by Stanford University or the official OpenJarvis team</b>.</p>
</div>

> **BETA NOTICE (`v0.9.1-beta`):** This release is a **beta** ([release tag](https://github.com/Manoj-G-K-24/OpenJarvis/tree/v0.9.1-beta)). First-time setup (`scripts\setup_windows.ps1`) has **not yet been tested on a completely blank computer**. **Google Calendar/Gmail**, **Telegram**, **Voice ID**, and the **`"Hey Krishna"`** wake word are **experimental** and **off by default**. The upstream first-launch "Win a Mac mini" popup, analytics, and leaderboard sharing are **disabled by default**.

---

## Credits & Upstream Project
This repository is built on top of **[Stanford OpenJarvis](https://github.com/open-jarvis/OpenJarvis)** (`Apache-2.0` license — original [LICENSE](LICENSE) preserved).  
Original OpenJarvis documentation, paper, and community:
- Project site: https://openjarvis.stanford.edu/
- Upstream repo: https://github.com/open-jarvis/OpenJarvis
- Docs: https://open-jarvis.github.io/OpenJarvis/

### What Is Added in This Fork
- **Custom Holographic Web Interface** (`frontend/src/components/VedicInterface/`): offline-bundled fonts, smooth portal mode switch, works cleanly even with zero custom images (users can add their own images under `frontend/public/assets/vedic/`).
- **Local-first Brain Routing & Encrypted Key Store** (`provider_keys.py`, `provider_routes.py`): **Ollama (local) by default** — nothing is sent to any cloud service until you enter your own API key and select a provider. Supports Gemini, Claude, OpenAI, NVIDIA, ElevenLabs, Sarvam, and Ollama. Keys are encrypted locally with Windows DPAPI in `~/.openjarvis/provider_keys.json`.
- **English + Kannada Voice & Text Support**: quick `EN / ಕನ್ನಡ` toggle, Kannada replies in everyday script, optional Gemini STT/TTS and ElevenLabs `eleven_v3` male voice picker (with 0-credit preview and credit warnings). Local Piper is strictly for English.
- **Instant No-LLM Commands** (`instant_commands.py`): time, date, volume, mute, media, brightness, lock, allowlisted open/close apps, timers, stop/pause/resume/clear, plus redacted action log.
- **Local Memory, Notes, Reminders & Morning Brief** (`daily_store.py`): SQLite database strictly on your laptop, explicit-only memory, background reminder scheduler with missed-on-restart detection, persona settings (name, tone, answer length), and cloud privacy guards.
- **Tools & Approval Cards** (`phase6_tools.py`): weather (Open-Meteo), web search (DuckDuckGo), RSS news (source-labeled, untrusted data), clipboard, **user-chosen folder-restricted file access**, study helper / translate-to-Kannada, and UI approval cards (no answer = no; requires explicit UI click header).
- **Health Panel, Safe Backups & Launchers** (`finishing.py`, `scripts/`): free disk & status panel, safe zip backups excluding keys/tokens/voiceprints, tested restore helper ([docs/RESTORE_GUIDE.md](docs/RESTORE_GUIDE.md)), `Ctrl+Alt+M` mute shortcut, Start with Windows toggle (**OFF by default**), and one-click batch launchers.

---

## Experimental Features (OFF by Default)
| Feature | Default | Notes |
| :--- | :--- | :--- |
| **Voice ID** (`sherpa-onnx` CAM++) | OFF (`voice_id_enabled = false`) | Built & unit-tested; real-mic threshold tuning pending. |
| **"Hey Krishna" Wake Word** (`sherpa-onnx` KWS) | OFF (`wake_word = "hey_jarvis"`) | Passes generated speech; real-voice Indian English testing pending. |
| **Google Calendar & Gmail** (read + draft only) | OFF | All Gmail send paths hard-blocked in code (`HTTP 403`). Live OAuth untested. |
| **Telegram Bot** (owner `chat_id` lock) | OFF | Emails, files, clipboard, and approvals blocked over Telegram. Live bot untested. |
| **Browser clicking & form filling** | Pending | Opening `http://`/`https://` URLs works; automated clicking/form-filling is pending. |

---

## Requirements (Windows 11 — Tested)
> **Other operating systems (macOS, Linux):** **Untested** for the fork additions. Upstream OpenJarvis supports macOS/Linux/WSL2.

- **OS:** Windows 11 64-bit
- **RAM:** 8 GB minimum (tested on 7.75 GB RAM + 2 GB VRAM MX350)
- **Tools:**
  - [Git](https://git-scm.com/)
  - [Python 3.11+](https://www.python.org/) (tested with 3.12)
  - [uv](https://docs.astral.sh/uv/)
  - [Node.js 22+](https://nodejs.org/)
  - [Ollama](https://ollama.com/) (for free local brain)
  - *Optional (for building `openjarvis_rust`):* Rust toolchain + Visual Studio 2022 C++ Build Tools (x64)

---

## Step-by-Step Windows Installation (From This Repo)

```powershell
# 1. Clone this repository (or your own fork)
git clone https://github.com/Manoj-G-K-24/OpenJarvis.git
cd OpenJarvis

# 2. Run the setup script (add -WithVoiceExtras to include local Whisper, Piper, Wake Word & Voice ID)
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -WithVoiceExtras

# 3. Pull a small free local model for Ollama
ollama pull qwen2.5:1.5b

# 4. Start the assistant (opens http://127.0.0.1:8000)
scripts\start_krishna.bat
```

- For a compact floating orb window, run `scripts\start_krishna_orb.bat`.
- The app listens strictly on **`127.0.0.1:8000`** (never exposed to your local network or internet).
- **Important:** Every time you run `uv sync`, `uv` uninstalls the editable `openjarvis_rust` extension. Re-run `setup_windows.ps1` (or `maturin develop`) afterwards.

---

## Optional API Keys (Added by You in the UI)
Everything starts cleanly **with zero API keys** using local Ollama.  
To use optional cloud models or voices, open **Settings (sliders)** in the web UI and paste your own keys (encrypted locally via Windows DPAPI, never committed):

- **Gemini (optional cloud brain / Kannada STT & TTS):** https://aistudio.google.com/apikey
- **ElevenLabs (optional `eleven_v3` Kannada male voice):** https://elevenlabs.io/ (restricted keys need `text_to_speech`, `voices_read`, and `user_read` permissions)
- **Google Calendar / Gmail (experimental, read + draft only):** create a Desktop App OAuth JSON in [Google Cloud Console](https://console.cloud.google.com) and save it to `~/.openjarvis/google_client_secret.json`.
- **Telegram (experimental):** create a bot via `@BotFather`, paste the token in **Connections**, send `hi` to your bot, click **Detect my chat_id**, then **Lock**.

---

## Forking & Customising
1. Fork this repository on GitHub and clone your fork.
2. Change your assistant's name in **`~/.openjarvis/config.toml`** under `[assistant]`:
   ```toml
   [assistant]
   name = "MyAssistant"
   ```
3. **Custom images (optional):** The web UI looks clean without any images. To add your own portal/background artwork, place WebP files at:
   - `frontend/public/assets/vedic/krishna.webp`
   - `frontend/public/assets/vedic/vishvarupa.webp`
   Then rebuild with `cd frontend && npm run build`. (These paths are gitignored so private images are never committed.)
4. **Backups & Restore:** Use **Health & Backup → Create Backup** in the UI; restore instructions are in [docs/RESTORE_GUIDE.md](docs/RESTORE_GUIDE.md).

---

## Privacy, Costs & Limits
- **Local by default:** Chat defaults to local Ollama. Memories, notes, reminders, clipboard, and allowed-folder files are **never** sent to any cloud model without your explicit approval.
- **No saved audio:** Microphone audio is processed in memory only and discarded immediately.
- **Never commit secrets:** `.gitignore` blocks keys, tokens, voiceprints, databases, models, private design folders, and recordings.
- **Free-tier limits:** Cloud providers (Gemini / ElevenLabs) enforce RPM/RPD/credit caps. When a free limit is hit (`HTTP 429`), the app shows a warning and falls back to local Ollama (or text-only for Kannada TTS). On Google's free tier, Google may use API inputs/outputs to improve its products.
- **Zero billing enabled:** Do not enable billing unless you explicitly choose a paid plan.

---

## Third-Party Licences
This project's source code inherits OpenJarvis's **Apache-2.0** license ([LICENSE](LICENSE)). Optional voice/wake dependencies have separate licences — review before any commercial use:

| Component | Licence | Commercial Use Note |
| :--- | :--- | :--- |
| **OpenJarvis** (upstream code) | Apache-2.0 | Permissive |
| **`piper-tts`** (`speech-piper` extra) | **GPL-3.0-or-later** | Copyleft; optional extra only |
| **`en_US-lessac-medium`** voice | MIT repo / **non-commercial dataset** (`lessac_blizzard2013`) | Replace voice before any commercial use |
| **`openwakeword`** (code) | Apache-2.0 | Permissive |
| **`hey_jarvis` + feature extractors** | **CC BY-NC-SA 4.0** | Non-commercial, share-alike; replace before commercial use |
| **`sherpa-onnx`** | Apache-2.0 | Permissive |
| **`3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx`** | Apache-2.0 weights (VoxCeleb dataset caveat) | Review dataset terms before commercial use |
| **`sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01`** | Apache-2.0 archive (GigaSpeech dataset caveat) | Review dataset terms before commercial use |
| **Bundled fonts** (`Cormorant Garamond`, `Lato`, `Source Code Pro`) | SIL OFL 1.1 | Permissive |

---

## Troubleshooting
- **Blank or old UI after updating:** hard-refresh your browser (`Ctrl+Shift+R`) and rebuild `cd frontend && npm run build`.
- **`openjarvis_rust` import error:** `uv sync` removes editable Rust extensions; re-run `scripts\setup_windows.ps1` (requires Rust + VS C++ Build Tools).
- **Ollama unreachable:** ensure the Ollama desktop app or `ollama serve` is running and `qwen2.5:1.5b` is pulled.
- **Microphone not working:** check Windows microphone permissions and click once on the page so browser audio playback unlocks.
- **File commands say "Blocked":** add your chosen folder under **Tools (wrench) → Folders** first.
- **ElevenLabs returns HTTP 400 / 401:** paste the full key starting with `sk_` (not the key ID) with `text_to_speech`, `voices_read`, and `user_read` permissions enabled.
