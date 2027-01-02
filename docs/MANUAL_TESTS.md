# Krishna Assistant — Manual Tests

> Collect manual tests here after each phase. Do **not** merge a phase branch into `main` until Manoj confirms its tests passed.

---

## Phase 0 (`feature/voice-id`) — Conversation Mode & Voice ID
1. Start server on `127.0.0.1:8000` and hard-refresh (`Ctrl+Shift+R`).
2. Say **`"Hey Jarvis"`** once; confirm status becomes **`AWAKE · LISTENING`**.
3. Ask 3 follow-up questions spaced ~30 s apart **without** repeating `"Hey Jarvis"`. Confirm it stays awake and answers each aloud.
4. Say **`"go to sleep"`**; confirm it immediately returns to **`WAITING FOR HEY JARVIS`**.
5. Open the **Voice ID** panel (shield icon), record 3 natural sentences with your normal mic, enable `voice_id_enabled = true` in `~/.openjarvis/config.toml`, restart, and note your **`Last match:`** score.
6. Verify another voice (or short clip) is rejected and does **not** reset the 90 s timer.
7. Confirm typed chat still works regardless of Voice ID / mute state.

---

## Phase 1 (`feature/online-brain`) — Online Brain & Provider Settings
1. Open the **Settings (sliders)** button on the main Vedic interface (`http://127.0.0.1:8000`).
2. Confirm all 7 providers appear: **Gemini**, **Claude**, **OpenAI**, **NVIDIA**, **ElevenLabs**, **Sarvam**, and **Ollama**.
3. Enter your **Gemini free-tier API key** (never share it in chat or commit it), click **Save**, then confirm:
   - Key is masked (e.g. `••••xxxx`) after reload.
   - `~/.openjarvis/provider_keys.json` stores an encrypted blob (`dpapi:...` on Windows), not plaintext.
4. Click **Test** on Gemini; confirm it reports success (or a clear error if invalid/rate-limited).
5. Click **Use this** on Gemini; confirm the main interface header displays **`CLOUD`** (defaults to `gemini-3.8-flash`, automatically falls back to `gemini-3.5-flash-lite` on HTTP 503/timeout, then local Ollama).
6. Send a chat message and verify:
   - Reply returns quickly from Gemini (if `gemini-3.8-flash` is experiencing high demand, fallback reason notes `gemini-3.5-flash-lite`).
   - Reply time is displayed.
7. Temporarily enter an invalid key (or switch offline) and send a message; confirm it **automatically falls back to local Ollama**, displays **`LOCAL`**, and tells you why it fell back.
8. Switch back to your valid Gemini key (or Ollama) and verify **Remove** deletes the key cleanly.

---

## Phase 2 (`feature/kannada-voice`) — Kannada & Male Voice
1. Hard-refresh (`Ctrl+Shift+R`) at `http://127.0.0.1:8000`.
2. Click the **`EN`** button in the top bar so it switches to **`ಕನ್ನಡ`**.
3. Open **Settings (sliders)** and confirm the **Language & Male Voice (Phase 2)** panel shows Language (`English` / `Kannada`), Voice (`Charon`, `Orus`, `Puck`, `Fenrir`, `Enceladus`), TTS mode, and STT mode.
4. Ask a question in **English** or **Kannada** (typed or spoken):
   - Confirm Krishna replies in simple, everyday **Kannada script** (no Latin transliteration).
   - Confirm the reply plays in the **Gemini male voice (`Charon`)** without audio files saved locally.
5. Switch back to **`EN`** and confirm normal English replies and local Piper voice still work.
6. Set TTS mode to **Local Piper Only** and confirm offline fallback works cleanly.

---

## Phase 3 (`feature/hey-krishna`) — "Hey Krishna" Wake Word
1. In `C:\Users\manoj\.openjarvis\config.toml`, set `wake_word = "hey_krishna"` (keep `wake_word = "hey_jarvis"` anytime to switch back).
2. Restart the server and hard-refresh (`Ctrl+Shift+R`) at `http://127.0.0.1:8000`.
3. Confirm the top bar shows **`Waiting for Hey Krishna`**.
4. Say **`"Hey Krishna"`** in your normal Indian English accent; confirm it switches to **`Awake · Listening`**.
5. Test with a pause after `"Hey Krishna"` and in one breath (`"Hey Krishna what time is it?"`).
6. Leave TV/fan noise on briefly to check for false triggers.
7. Switch back to `wake_word = "hey_jarvis"` to verify fallback still works.

---

## Phase 4 (`feature/instant-commands`) — Instant Commands (No LLM)
1. Type or say **`"What time is it?"`** and **`"ಸಮಯ ಎಷ್ಟು"`** — confirm instant reply without calling Gemini/Ollama.
2. Test **`"volume up"`**, **`"volume down"`**, **`"mute"`**, and **`"next song"`**.
3. Test **`"open notepad"`** and **`"close notepad"`** (allowlisted apps only).
4. Test **`"set a timer for 10 seconds"`**.
5. Check `~/.openjarvis/action_log.jsonl` records each action cleanly with secrets redacted.

---

## Phase 5 (`feature/memory-daily`) — Local Memory, Notes, Reminders & Daily Use
1. Hard-refresh **`http://127.0.0.1:8000`** (`Ctrl+Shift+R`) and click the **Memory & Daily (calendar-clock)** icon in the top bar.
2. Under **You**, set what to call you (e.g. `Manoj`), **Tone**, and **Answer Length**, then click **Save Persona Settings**.
3. Type or say **`"remember that my bike key is on the shelf"`** (or **`"ನೆನಪಿಟ್ಟುಕೋ ನಾಳೆ ಮೀಟಿಂಗ್ ಇದೆ"`**) — confirm it saves locally under **Memory** and never auto-saves normal chat.
4. Type **`"send my notes to gemini"`** — confirm Krishna **asks for approval** and does NOT call Gemini.
5. Add a reminder (e.g. 0.2 min), wait ~15 s → confirm status changes from `PENDING` to `FIRED`.
6. Type **`"morning brief"`** and **`"what did I miss?"`** — confirm it mentions weather, email, and calendar are **not connected yet**.
7. Add, edit (via chat: `edit note #1 to ...`), and delete items in both English and Kannada.


---

## Phase 7 (`feature/connections`) — Untested Live Items (Requires Real Google / Telegram Setup)
1. Real Google OAuth Desktop sign-in using `C:\Users\manoj\.openjarvis\google_client_secret.json`.
2. Live Google Calendar events appearing in **Connections → Events**, chat (`"what's on my calendar"`, `"ಕ್ಯಾಲೆಂಡರ್"`), and **Morning Brief**.
3. Live Gmail inbox reading (`"check my emails"`, `"ಇಮೇಲ್"`).
4. Live Gmail draft creation appearing in Gmail Drafts (never sent).
5. Live expired-token / revoked-access reconnect flow in Google.
6. Live Telegram bot token entry, in-app **Detect my chat_id**, **Lock**, and live bot polling from a real Telegram account.


---

## Phase 8 (`feature/finishing`) — Untested Live Items
1. Double-click `scripts/start_krishna.bat` and verify it launches the server and opens `http://127.0.0.1:8000`.
2. Double-click `scripts/start_krishna_orb.bat` and verify the compact floating Edge app window (`420x420`) works cleanly.
3. Press **`Ctrl+Alt+M`** in the browser window and verify the microphone toggles mute/unmute.
4. Click **Start with Windows → ON**, verify `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\KrishnaAssistant.bat` is created, then toggle it back **OFF** if you prefer manual start.
5. Open the **Health & Backup** (pulse icon) panel → click **Create Backup** → inspect the zip in `C:\Users\manoj\.openjarvis\backups\` and confirm it contains no keys, tokens, or voiceprints.
6. *(Note: native OS tray icon / always-on-top Tauri orb wrapper is not built yet; `start_krishna_orb.bat` provides the compact floating orb window.)*
