import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  Activity,
  AlertCircle,
  AudioWaveform,
  Box,
  CalendarClock,
  Link2,
  MessageSquare,
  Mic,
  MicOff,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Terminal,
  Wrench,
  X,
  Zap,
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// Local bundled fonts (offline-first, zero CDN requests)
import '@fontsource/cormorant-garamond/500.css';
import '@fontsource/cormorant-garamond/600.css';
import '@fontsource/lato/400.css';
import '@fontsource/lato/700.css';
import '@fontsource/source-code-pro/400.css';
import '@fontsource/source-code-pro/500.css';

import {
  checkHealth,
  fetchServerInfo,
  fetchSpeechHealth,
  fetchTtsHealth,
} from '../../lib/api';
import {
  MantraPortal,
  type AssistantVisualState,
  type PortalProjection,
} from './MantraPortal';
import {
  useVedicVoice,
  type VoiceIdStatus,
  type VoiceIdVerifyResult,
  type WakeDebugEvent,
} from './useVedicVoice';
import { ProviderSettingsModal } from './ProviderSettingsModal';
import { DailyPanel } from './DailyPanel';
import { ToolsPanel } from './ToolsPanel';
import { ConnectionsPanel } from './ConnectionsPanel';
import { FinishingPanel } from './FinishingPanel';
import './vedic.css';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  delayMs?: number;
  firstAudioMs?: number;
}

const SENTENCE_SPLIT = /(?<=[.!?…])\s+/;
const MIN_SENTENCE_CHARS = 18;

const VOICE_LABELS: Record<AssistantVisualState, string> = {
  idle: 'Voice: Standby',
  listening: 'Voice: Listening',
  thinking: 'Voice: Thinking',
  speaking: 'Voice: Speaking',
};

function makeId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export const VedicInterface: React.FC = () => {
  const navigate = useNavigate();

  const [assistantName, setAssistantName] = useState<string>('Assistant');
  const [modelName, setModelName] = useState<string>('');
  const [silenceSeconds, setSilenceSeconds] = useState<number>(1.8);
  const [wakeWordEnabled, setWakeWordEnabled] = useState<boolean>(false);
  const [wakeWord, setWakeWord] = useState<string>('hey_krishna');
  const [conversationTimeoutSeconds, setConversationTimeoutSeconds] = useState<number>(90);
  const [voiceIdEnabled, setVoiceIdEnabled] = useState<boolean>(false);
  const [voiceIdPanelOpen, setVoiceIdPanelOpen] = useState<boolean>(false);
  const [voiceIdStatus, setVoiceIdStatus] = useState<VoiceIdStatus | null>(null);
  const [lastVoiceMatch, setLastVoiceMatch] = useState<VoiceIdVerifyResult | null>(null);
  const [lastWakeEvent, setLastWakeEvent] = useState<WakeDebugEvent | null>(null);
  const [wakeTestMode, setWakeTestMode] = useState<boolean>(false);
  const [voiceIdNotice, setVoiceIdNotice] = useState<string | null>(null);
  const [confirmAction, setConfirmAction] = useState<'forget' | 'relearn' | null>(null);
  const [providerModalOpen, setProviderModalOpen] = useState<boolean>(false);
  const [dailyPanelOpen, setDailyPanelOpen] = useState<boolean>(false);
  const [toolsPanelOpen, setToolsPanelOpen] = useState<boolean>(false);
  const [connectionsPanelOpen, setConnectionsPanelOpen] = useState<boolean>(false);
  const [finishingPanelOpen, setFinishingPanelOpen] = useState<boolean>(false);
  const [chatSource, setChatSource] = useState<'cloud' | 'local'>('local');
  const [activeProviderName, setActiveProviderName] = useState<string>('ollama');
  const [replyLanguage, setReplyLanguage] = useState<'en' | 'kn'>('en');
  const [ttsMode, setTtsMode] = useState<'auto' | 'elevenlabs' | 'gemini' | 'piper'>('auto');
  const [sttMode, setSttMode] = useState<'auto' | 'gemini' | 'local'>('auto');
  const [geminiConfigured, setGeminiConfigured] = useState<boolean>(false);
  const [elevenlabsConfigured, setElevenlabsConfigured] = useState<boolean>(false);

  const [serverOk, setServerOk] = useState<boolean | null>(null);
  const [ollamaOk, setOllamaOk] = useState<boolean | null>(null);
  const [sttAvailable, setSttAvailable] = useState<boolean | null>(null);
  const [ttsAvailable, setTtsAvailable] = useState<boolean | null>(null);

  const [projection, setProjection] = useState<PortalProjection>(() => {
    try {
      const saved = localStorage.getItem('vedic-projection');
      return saved === 'vishvarupa' ? 'vishvarupa' : 'sudarshana';
    } catch {
      return 'sudarshana';
    }
  });
  const [transcriptOpen, setTranscriptOpen] = useState<boolean>(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [isThinking, setIsThinking] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [bgVishvarupaBroken, setBgVishvarupaBroken] = useState(false);
  const [bgKrishnaBroken, setBgKrishnaBroken] = useState(false);

  const handleProjectionChange = useCallback((next: PortalProjection) => {
    setProjection(next);
    try {
      localStorage.setItem('vedic-projection', next);
    } catch {
      /* ignore storage errors */
    }
  }, []);
  const [tabHidden, setTabHidden] = useState(
    typeof document !== 'undefined' ? document.hidden : false,
  );

  const [lastDelayMs, setLastDelayMs] = useState<number | null>(null);
  const [lastFirstAudioMs, setLastFirstAudioMs] = useState<number | null>(null);

  const messagesRef = useRef<ChatMessage[]>([]);
  messagesRef.current = messages;
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const chatAbortRef = useRef<AbortController | null>(null);
  const activeAssistantIdRef = useRef<string | null>(null);

  const refreshStatus = useCallback(async () => {
    try {
      const info = await fetchServerInfo();
      setServerOk(true);
      if (info.assistant_name) setAssistantName(info.assistant_name);
      if (info.model) setModelName(info.model);
      if (typeof info.silence_seconds === 'number' && info.silence_seconds > 0) {
        setSilenceSeconds(info.silence_seconds);
      }
      if (typeof info.wake_word_enabled === 'boolean') {
        setWakeWordEnabled(info.wake_word_enabled);
      }
      if (info.wake_word) {
        setWakeWord(info.wake_word);
      }
      if (
        typeof info.conversation_timeout_seconds === 'number' &&
        info.conversation_timeout_seconds > 0
      ) {
        setConversationTimeoutSeconds(info.conversation_timeout_seconds);
      }
      if (typeof info.voice_id_enabled === 'boolean') {
        setVoiceIdEnabled(info.voice_id_enabled);
      }
    } catch {
      setServerOk(false);
      setOllamaOk(false);
      return;
    }

    const [healthy, stt, tts, vid, prov, vs] = await Promise.all([
      checkHealth().catch(() => false),
      fetchSpeechHealth().catch(() => ({ available: false })),
      fetchTtsHealth().catch(() => ({ available: false })),
      fetch('/v1/speech/voice-id/health')
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch('/v1/providers')
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch('/v1/providers/voice-settings')
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ]);
    setOllamaOk(healthy);
    setSttAvailable(stt.available);
    setTtsAvailable(tts.available);
    if (vid) setVoiceIdStatus(vid as VoiceIdStatus);
    if (prov?.active) {
      setChatSource(prov.active.is_cloud ? 'cloud' : 'local');
      setActiveProviderName(prov.active.provider || 'ollama');
      if (prov.active.model) setModelName(prov.active.model);
    }
    if (vs) {
      if (vs.reply_language === 'kn' || vs.reply_language === 'en') setReplyLanguage(vs.reply_language);
      if (vs.tts_mode) setTtsMode(vs.tts_mode);
      if (vs.stt_mode) setSttMode(vs.stt_mode);
      setGeminiConfigured(Boolean(vs.gemini_configured));
      setElevenlabsConfigured(Boolean(vs.elevenlabs_configured));
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  useEffect(() => {
    const onVis = () => setTabHidden(document.hidden);
    document.addEventListener('visibilitychange', onVis);
    return () => document.removeEventListener('visibilitychange', onVis);
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, transcriptOpen]);

  const handleFirstAudio = useCallback((ms: number) => {
    setLastFirstAudioMs(ms);
    const activeId = activeAssistantIdRef.current;
    if (!activeId) return;
    setMessages((prev) =>
      prev.map((m) => (m.id === activeId ? { ...m, firstAudioMs: ms } : m)),
    );
  }, []);

  const sendMessageRef = useRef<
    ((text: string, voiceMeta?: { sttMs: number; eosAt: number }) => Promise<void>) | null
  >(null);

  const preferCloudVoice =
    elevenlabsConfigured ||
    (geminiConfigured && (ttsMode === 'gemini' || ttsMode === 'elevenlabs' || (ttsMode === 'auto' && replyLanguage === 'kn') || sttMode === 'gemini'));

  const voice = useVedicVoice({
    silenceSeconds,
    conversationTimeoutSeconds,
    isThinking,
    sttAvailable,
    wakeWordEnabled,
    wakeWord,
    voiceIdEnabled,
    replyLanguage,
    preferCloudVoice,
    onVoiceIdResult: (res) => setLastVoiceMatch(res),
    onWakeDebug: (ev) => {
      setLastWakeEvent(ev);
      console.info(
        `[WakeTest] ${ev.detected ? 'DETECTED' : 'NOT DETECTED'} engine=${ev.engine} kw=${ev.wake_word} score=${ev.score} thr=${ev.threshold} (${ev.ms}ms)`,
      );
    },
    onSleepPhrase: () => setErrorMsg(null),
    onTranscript: (text, timings) => {
      setErrorMsg(null);
      void sendMessageRef.current?.(text, timings);
    },
    onError: (msg) => setErrorMsg(msg),
    onFirstAudio: handleFirstAudio,
  });

  const handleEnrollSample = useCallback(
    async (reset = false) => {
      setVoiceIdNotice(reset ? 'Speak sentence 1 of 3 to re-learn your voice…' : 'Speak a natural sentence into your mic…');
      setConfirmAction(null);
      const result = await voice.captureNextEnrollSample(reset);
      if (!result.ok) {
        setVoiceIdNotice(result.error || 'Could not capture voice sample.');
        return;
      }
      if (result.status) {
        const nextStatus = result.status;
        setVoiceIdStatus((prev) => ({
          available: true,
          enabled: voiceIdEnabled,
          threshold: prev?.threshold ?? 0.65,
          min_seconds: prev?.min_seconds ?? 0.8,
          enrolled: nextStatus.enrolled,
          sample_count: nextStatus.sample_count,
          required_samples: nextStatus.required_samples,
        }));
        const count = result.status.sample_count;
        const req = result.status.required_samples;
        setVoiceIdNotice(
          result.status.enrolled
            ? `Enrolled (${count}/${req} samples). Ready for verification.`
            : `Saved sample ${count}/${req}. Speak another sentence.`,
        );
      }
    },
    [voice, voiceIdEnabled],
  );

  const handleForgetVoice = useCallback(async () => {
    setConfirmAction(null);
    try {
      const res = await fetch('/v1/speech/voice-id/forget', { method: 'POST' });
      const data = await res.json();
      setVoiceIdStatus((prev) =>
        prev ? { ...prev, enrolled: false, sample_count: 0, ...data } : prev,
      );
      setLastVoiceMatch(null);
      setVoiceIdNotice('Voiceprint deleted.');
    } catch {
      setVoiceIdNotice('Failed to delete voiceprint.');
    }
  }, []);

  const ttsAvailableRef = useRef<boolean | null>(null);
  ttsAvailableRef.current = ttsAvailable;

  const sendMessage = useCallback(
    async (rawText: string, voiceMeta?: { sttMs: number; eosAt: number }) => {
      const text = rawText.trim();
      if (!text || isThinking) return;

      setErrorMsg(null);
      setInput('');
      setTranscriptOpen(true);
      voice.unlockAudio();
      voice.stopPlayback();

      const refTime = voiceMeta ? voiceMeta.eosAt : performance.now();
      const userMsg: ChatMessage = { id: makeId(), role: 'user', content: text };
      const assistantId = makeId();
      activeAssistantIdRef.current = assistantId;
      const assistantMsg: ChatMessage = { id: assistantId, role: 'assistant', content: '' };

      const historyPayload = [...messagesRef.current, userMsg].map((m) => ({
        role: m.role,
        content: m.content,
      }));

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setIsThinking(true);
      setLastFirstAudioMs(null);

      const speakTurnId = voice.startSpeechTurn(refTime);
      const ac = new AbortController();
      chatAbortRef.current = ac;

      let fullContent = '';
      let pendingSentence = '';
      let shortPrefix = '';
      let firstTokenRecorded = false;
      let queuedAnySpeech = false;

      const canAttemptTts = () => ttsAvailableRef.current !== false;

      const flushCompleteSentences = () => {
        if (!canAttemptTts()) return;
        const parts = pendingSentence.split(SENTENCE_SPLIT);
        if (parts.length <= 1) return;
        for (let i = 0; i < parts.length - 1; i += 1) {
          const candidate = `${shortPrefix} ${parts[i]}`.trim();
          if (candidate.length >= MIN_SENTENCE_CHARS) {
            queuedAnySpeech = true;
            voice.enqueueSentence(candidate, speakTurnId);
            shortPrefix = '';
          } else {
            shortPrefix = candidate;
          }
        }
        pendingSentence = parts[parts.length - 1];
      };

      try {
        const res = await fetch('/v1/providers/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          signal: ac.signal,
          body: JSON.stringify({
            model: modelName || undefined,
            reply_language: replyLanguage,
            voice: Boolean(voiceMeta),
            messages: historyPayload,
          }),
        });

        if (!res.ok) {
          const detail = await res.text().catch(() => '');
          if (res.status === 503 || res.status === 502) {
            setOllamaOk(false);
            throw new Error('Ollama is unavailable. Start Ollama and try again.');
          }
          throw new Error(detail || `Server error (${res.status})`);
        }

        const reader = res.body?.getReader();
        if (!reader) throw new Error('Streaming response unavailable.');

        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split('\n');
          buffer = lines.pop() ?? '';

          for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed.startsWith('data:')) continue;
            const data = trimmed.slice(5).trim();
            if (data === '[DONE]') continue;

            let parsed: {
              type?: string;
              content?: string;
              source?: 'cloud' | 'local';
              provider?: string;
              model?: string;
              fallback_reason?: string;
              message?: string;
              choices?: Array<{ delta?: { content?: string } }>;
            };
            try {
              parsed = JSON.parse(data);
            } catch {
              continue;
            }
            if (parsed.type === 'meta') {
              if (parsed.source) setChatSource(parsed.source);
              if (parsed.provider) setActiveProviderName(parsed.provider);
              if (parsed.fallback_reason) setErrorMsg(parsed.fallback_reason);
              continue;
            }
            if (parsed.type === 'error' && parsed.message) {
              setErrorMsg(parsed.message);
              continue;
            }
            const delta = parsed.type === 'delta' ? parsed.content : parsed.choices?.[0]?.delta?.content;
            if (!delta) continue;

            if (!firstTokenRecorded) {
              firstTokenRecorded = true;
              const delayMs = performance.now() - refTime;
              setLastDelayMs(delayMs);
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, delayMs } : m)),
              );
            }

            fullContent += delta;
            pendingSentence += delta;
            flushCompleteSentences();

            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: fullContent } : m,
              ),
            );
          }
        }

        if (canAttemptTts()) {
          const tail = `${shortPrefix} ${pendingSentence}`.trim();
          if (tail) {
            queuedAnySpeech = true;
            voice.enqueueSentence(tail, speakTurnId);
          }
        } else if (!queuedAnySpeech && fullContent.trim()) {
          setErrorMsg('Local voice output (Piper) is unavailable — check server TTS health.');
        }

        if (!fullContent.trim()) {
          setErrorMsg('The local model returned an empty reply.');
        }

        setServerOk(true);
        setOllamaOk(true);
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const msg =
          err instanceof TypeError
            ? 'Cannot reach the local OpenJarvis server on 127.0.0.1.'
            : err instanceof Error
              ? err.message
              : 'Failed to get reply from local model.';
        setErrorMsg(msg);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId && !m.content
              ? { ...m, content: `_${msg}_` }
              : m,
          ),
        );
      } finally {
        setIsThinking(false);
        if (chatAbortRef.current === ac) chatAbortRef.current = null;
      }
    },
    [isThinking, modelName, voice],
  );

  useEffect(() => {
    sendMessageRef.current = sendMessage;
  }, [sendMessage]);

  useEffect(() => {
    return () => {
      chatAbortRef.current?.abort();
    };
  }, []);

  const visualState: AssistantVisualState = useMemo(() => {
    if (voice.isSpeaking) return 'speaking';
    if (voice.isTranscribing || isThinking) return 'thinking';
    if (voice.isHearingSpeech || voice.isAwake) return 'listening';
    return 'idle';
  }, [isThinking, voice.isAwake, voice.isHearingSpeech, voice.isSpeaking, voice.isTranscribing]);

  const statusText = useMemo(() => {
    if (voice.isMuted) return 'Mic: Muted';
    if (voice.isSpeaking) return 'Speaking';
    if (voice.isTranscribing || isThinking) return 'Thinking';
    if (voice.isAwake) {
      return voice.awakeRemainingSec !== null
        ? `Awake · Listening (${voice.awakeRemainingSec}s)`
        : 'Awake · Listening';
    }
    if (voice.isHearingSpeech && !wakeWordEnabled) return 'Listening';
    if (wakeWordEnabled) return `Waiting for ${voice.wakeDisplayName}`;
    return voice.micLive ? 'Mic: Live' : VOICE_LABELS[visualState];
  }, [
    isThinking,
    visualState,
    voice.awakeRemainingSec,
    voice.isAwake,
    voice.isHearingSpeech,
    voice.isMuted,
    voice.isSpeaking,
    voice.isTranscribing,
    voice.micLive,
    voice.wakeDisplayName,
    wakeWordEnabled,
  ]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.altKey && e.key.toLowerCase() === 'm') {
        e.preventDefault();
        voice.toggleMute();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [voice]);

  const handleMicToggle = () => {
    setErrorMsg(null);
    voice.toggleMute();
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void sendMessage(input);
  };

  const statusWarning = useMemo(() => {
    if (serverOk === false) return 'Local server unreachable on 127.0.0.1.';
    if (ollamaOk === false) return 'Ollama is unavailable. Start Ollama to chat locally.';
    if (sttAvailable === false) return 'Local mic transcription (faster-whisper) is unavailable.';
    if (ttsAvailable === false) return 'Local voice output (Piper) is unavailable.';
    return null;
  }, [ollamaOk, serverOk, sttAvailable, ttsAvailable]);

  return (
    <div className={`hud-root ${tabHidden ? 'hud-paused' : ''}`}>
      {/* Cross-fading Background Visuals (0.6s smooth fade, zero layout jump) */}
      {!bgVishvarupaBroken && (
        <img
          src="/assets/vedic/vishvarupa.webp"
          alt="Vishvarupa cosmic background"
          className="pointer-events-none absolute inset-0 w-full h-full object-cover object-center select-none"
          style={{
            opacity: projection === 'sudarshana' ? 0.85 : 0,
            transition: 'opacity 0.6s ease-in-out',
          }}
          onError={() => setBgVishvarupaBroken(true)}
        />
      )}
      {!bgKrishnaBroken && (
        <img
          src="/assets/vedic/krishna.webp"
          alt="Floating Krishna cosmic background"
          className="pointer-events-none absolute inset-0 w-full h-full object-cover object-center select-none"
          style={{
            opacity: projection === 'vishvarupa' ? 0.8 : 0,
            transition: 'opacity 0.6s ease-in-out',
          }}
          onError={() => setBgKrishnaBroken(true)}
        />
      )}
      {/* Edge Scrim matching code.html */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'linear-gradient(to bottom, rgba(15,13,24,0.55) 0%, rgba(15,13,24,0.15) 50%, rgba(15,13,24,0.65) 100%)',
        }}
        aria-hidden="true"
      />

      {/* Holographic Coordinate Grid Backdrop matching code.html */}
      <div className="pointer-events-none absolute inset-0 flex items-center justify-center" aria-hidden="true">
        <svg
          className="w-full h-full"
          style={{ color: 'rgba(174, 210, 255, 0.15)' }}
          viewBox="0 0 1280 1024"
          fill="none"
          preserveAspectRatio="xMidYMid slice"
        >
          <defs>
            <pattern id="hud-grid" width="64" height="64" patternUnits="userSpaceOnUse">
              <path d="M 64 0 L 0 0 0 64" fill="none" stroke="currentColor" strokeWidth="0.6" />
            </pattern>
          </defs>
          <rect width="1280" height="1024" fill="url(#hud-grid)" />
          <circle cx="640" cy="500" r="320" stroke="currentColor" strokeWidth="0.8" strokeDasharray="4 8" />
          <circle cx="640" cy="500" r="460" stroke="currentColor" strokeWidth="0.6" />
          <line x1="640" y1="0" x2="640" y2="1024" stroke="currentColor" strokeWidth="0.5" strokeDasharray="2 10" />
          <line x1="0" y1="500" x2="1280" y2="500" stroke="currentColor" strokeWidth="0.5" strokeDasharray="2 10" />
        </svg>
      </div>

      {/* Top Header matching Screenshot 2026-12-31 092624.png (full width, real status only) */}
      <header
        className="relative z-10 w-full px-6 pt-4 pb-3 flex items-center justify-between gap-4 shrink-0"
        style={{
          backgroundColor: 'rgba(15, 13, 24, 0.42)',
          borderBottom: '1px solid rgba(174, 210, 255, 0.2)',
        }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div
            className="w-10 h-10 rounded-full flex items-center justify-center shrink-0"
            style={{
              backgroundColor: 'var(--h-surface)',
              border: '1px solid rgba(174, 210, 255, 0.6)',
              color: 'var(--h-tertiary)',
            }}
          >
            <Box className="w-5 h-5" aria-hidden="true" />
          </div>
          <div className="flex flex-col min-w-0">
            <span
              className="hud-font-display text-2xl font-semibold leading-none truncate"
              style={{ color: 'var(--h-on-surface)' }}
              data-testid="assistant-name"
            >
              {assistantName}
            </span>
            <span
              className="hud-font-mono text-xs truncate"
              style={{ color: chatSource === 'cloud' ? 'var(--h-primary)' : 'var(--h-tertiary)' }}
              data-testid="model-name"
            >
              {chatSource === 'cloud' ? `CLOUD (${activeProviderName.toUpperCase()})` : 'LOCAL'}
              {modelName ? ` • ${modelName}` : ''}
            </span>
          </div>
        </div>

        {/* Center Status Pill (real values only) */}
        <div
          className="hidden md:flex items-center gap-5 px-5 py-1 rounded-full"
          style={{
            backgroundColor: 'var(--h-surface-low)',
            border: '1px solid rgba(174, 210, 255, 0.3)',
          }}
        >
          <div className="flex items-center gap-1.5">
            <span
              className="w-2 h-2 rounded-full"
              style={{
                backgroundColor:
                  serverOk && ollamaOk
                    ? 'var(--h-success)'
                    : serverOk === false || ollamaOk === false
                      ? 'var(--h-error)'
                      : 'var(--h-outline)',
              }}
              aria-hidden="true"
            />
            <span className="hud-font-mono text-xs" style={{ color: 'var(--h-on-surface)' }}>
              {serverOk && ollamaOk ? 'LOCAL: ONLINE' : serverOk === false ? 'SERVER: OFFLINE' : ollamaOk === false ? 'OLLAMA: OFFLINE' : 'CONNECTING'}
            </span>
          </div>
          <span
            className="hud-font-mono text-xs uppercase"
            style={{
              color:
                voice.isAwake || (voice.isHearingSpeech && !wakeWordEnabled)
                  ? 'var(--h-primary)'
                  : 'var(--h-tertiary)',
            }}
            data-testid="state-label"
          >
            {statusText}
          </span>
          {lastDelayMs !== null && (
            <span className="hud-font-mono text-xs" style={{ color: 'var(--h-primary)' }}>
              REPLY: {(lastDelayMs / 1000).toFixed(2)}s
            </span>
          )}
        </div>

        {/* Right Header Controls */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => {
              const next: 'en' | 'kn' = replyLanguage === 'en' ? 'kn' : 'en';
              setReplyLanguage(next);
              void fetch('/v1/providers/voice-settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ reply_language: next }),
              });
            }}
            aria-label="Toggle reply language between English and Kannada"
            title={replyLanguage === 'kn' ? 'Reply language: Kannada (click for English)' : 'Reply language: English (click for Kannada)'}
            className="inline-flex items-center justify-center px-3 h-10 rounded-full text-xs font-bold cursor-pointer transition-colors"
            style={{
              backgroundColor: replyLanguage === 'kn' ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: replyLanguage === 'kn' ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
            data-testid="language-toggle"
          >
            {replyLanguage === 'kn' ? 'ಕನ್ನಡ' : 'EN'}
          </button>

          <button
            type="button"
            onClick={() => (voice.isSpeaking ? voice.stopPlayback() : handleMicToggle())}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-bold cursor-pointer transition-colors"
            style={{
              backgroundColor: 'var(--h-surface)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
              color: voice.isMuted
                ? 'var(--h-error)'
                : voice.isSpeaking
                  ? 'var(--h-primary)'
                  : 'var(--h-tertiary)',
            }}
          >
            <span
              className="w-2 h-2 rounded-full shrink-0"
              style={{
                backgroundColor: voice.isMuted
                  ? 'var(--h-error)'
                  : voice.micLive
                    ? 'var(--h-success)'
                    : 'var(--h-outline)',
              }}
              aria-hidden="true"
            />
            <AudioWaveform className="w-3.5 h-3.5" aria-hidden="true" />
            <span>{statusText}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setFinishingPanelOpen((open) => !open);
              setConnectionsPanelOpen(false);
              setToolsPanelOpen(false);
              setDailyPanelOpen(false);
              setVoiceIdPanelOpen(false);
            }}
            aria-label="Open Health and Backup panel"
            title="Health Panel, Safe Backup & Start with Windows"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: finishingPanelOpen ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: finishingPanelOpen ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <Activity className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => {
              setConnectionsPanelOpen((open) => !open);
              setFinishingPanelOpen(false);
              setToolsPanelOpen(false);
              setDailyPanelOpen(false);
              setVoiceIdPanelOpen(false);
            }}
            aria-label="Open Connections panel"
            title="Google Calendar, Gmail (read/draft only) & Telegram"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: connectionsPanelOpen ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: connectionsPanelOpen ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <Link2 className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => {
              setToolsPanelOpen((open) => !open);
              setConnectionsPanelOpen(false);
              setDailyPanelOpen(false);
              setVoiceIdPanelOpen(false);
            }}
            aria-label="Open Tools and Approvals panel"
            title="Tools, Sources, Folders, Study & Approval Cards"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: toolsPanelOpen ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: toolsPanelOpen ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <Wrench className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => {
              setDailyPanelOpen((open) => !open);
              setToolsPanelOpen(false);
              setVoiceIdPanelOpen(false);
            }}
            aria-label="Open Memory and Daily panel"
            title="Memory, Notes, Reminders & Profile (local only)"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: dailyPanelOpen ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: dailyPanelOpen ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <CalendarClock className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => {
              setVoiceIdPanelOpen((open) => !open);
              setDailyPanelOpen(false);
              setConfirmAction(null);
            }}
            aria-label="Voice ID settings"
            title="Voice ID (enroll / re-learn / forget)"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: voiceIdPanelOpen ? 'var(--h-primary)' : 'var(--h-surface-high)',
              color: voiceIdPanelOpen ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <ShieldCheck className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => setTranscriptOpen((open) => !open)}
            aria-label={transcriptOpen ? 'Hide transcript' : 'Show transcript'}
            title={transcriptOpen ? 'Hide transcript' : 'Show transcript'}
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: transcriptOpen ? 'var(--h-tertiary)' : 'var(--h-surface-high)',
              color: transcriptOpen ? 'var(--h-on-tertiary)' : 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <MessageSquare className="w-4 h-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => setProviderModalOpen(true)}
            aria-label="Open settings"
            title="Provider & API Key Settings"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full cursor-pointer transition-colors"
            style={{
              backgroundColor: 'var(--h-surface-high)',
              color: 'var(--h-tertiary)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <SlidersHorizontal className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </header>

      {/* Live Wake Word Test Mode banner (no audio saved) */}
      {wakeTestMode && (
        <div
          className="relative z-20 max-w-2xl mx-auto mt-2 px-4 py-1.5 rounded-full hud-font-mono text-xs flex items-center gap-2"
          style={{
            backgroundColor: 'rgba(15, 13, 24, 0.92)',
            border: lastWakeEvent?.detected
              ? '1px solid rgba(110, 231, 183, 0.6)'
              : '1px solid rgba(174, 210, 255, 0.35)',
            color: lastWakeEvent?.detected ? '#6ee7b7' : '#e6e0f0',
          }}
        >
          <span>
            {lastWakeEvent
              ? `[${lastWakeEvent.at}] ${lastWakeEvent.detected ? 'DETECTED' : 'NOT DETECTED'} · ${lastWakeEvent.engine} · ${lastWakeEvent.wake_word} · score=${lastWakeEvent.score} · ${lastWakeEvent.ms}ms`
              : `Wake Test Mode ON — say "${voice.wakeDisplayName}" or any phrase (no audio saved)`}
          </span>
        </div>
      )}

      {/* Real error notice */}
      {(errorMsg || statusWarning) && (
        <div
          role="alert"
          className="relative z-20 max-w-2xl mx-auto mt-2 px-4 py-1.5 rounded-full flex items-center gap-2 text-xs"
          style={{
            backgroundColor: 'var(--h-error-container)',
            border: '1px solid rgba(255, 180, 171, 0.4)',
            color: 'var(--h-error)',
          }}
        >
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          <span>{errorMsg || statusWarning}</span>
        </div>
      )}

      {/* Main Holographic Stage */}
      <main className="relative z-10 flex-1 w-full max-w-7xl mx-auto px-6 py-4 flex flex-col justify-between gap-4 min-h-0">
        <div className="flex-1 flex flex-col items-center justify-center gap-6 min-h-0">
          {/* Circular 3D Holographic Portal with rotating Sanskrit mantra rings */}
          <MantraPortal
            state={visualState}
            projection={projection}
            assistantName={assistantName}
          />

          {/* Sudarshana Core / Vishvarupa Form Switcher */}
          <div
            className="relative z-20 flex items-center gap-1 p-1 rounded-full"
            style={{
              backgroundColor: 'var(--h-surface)',
              border: '1px solid rgba(174, 210, 255, 0.3)',
            }}
            role="group"
            aria-label="Portal projection switcher"
          >
            <button
              type="button"
              onClick={() => handleProjectionChange('sudarshana')}
              className="px-4 py-1 rounded-full text-xs font-bold cursor-pointer transition-colors"
              style={
                projection === 'sudarshana'
                  ? { backgroundColor: 'var(--h-tertiary)', color: 'var(--h-on-tertiary)' }
                  : { color: 'var(--h-on-surface-variant)' }
              }
            >
              Sudarshana Core
            </button>
            <button
              type="button"
              onClick={() => handleProjectionChange('vishvarupa')}
              className="px-4 py-1 rounded-full text-xs font-bold cursor-pointer transition-colors"
              style={
                projection === 'vishvarupa'
                  ? { backgroundColor: 'var(--h-tertiary)', color: 'var(--h-on-tertiary)' }
                  : { color: 'var(--h-on-surface-variant)' }
              }
            >
              Vishvarupa Form
            </button>
          </div>
        </div>

        {/* Bottom Command Dock matching code.html */}
        <form
          onSubmit={handleSubmit}
          aria-label="Message input"
          className="relative z-20 w-full max-w-3xl mx-auto flex items-center gap-2.5 shrink-0"
        >
          <div
            className="flex-1 flex items-center gap-2.5 px-4 py-2.5 rounded-full"
            style={{
              backgroundColor: 'rgba(32, 30, 42, 0.92)',
              border: '1px solid rgba(174, 210, 255, 0.4)',
            }}
          >
            <Terminal
              className="w-4 h-4 shrink-0"
              style={{ color: 'var(--h-tertiary)' }}
              aria-hidden="true"
            />
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={`Enter voice or message for ${assistantName}...`}
              disabled={isThinking}
              aria-label={`Message ${assistantName}`}
              className="w-full bg-transparent border-0 p-0 text-sm outline-none"
              style={{ color: 'var(--h-on-surface)' }}
            />
          </div>

          <button
            type="button"
            onClick={handleMicToggle}
            aria-label={voice.isMuted ? 'Unmute microphone' : 'Mute microphone'}
            title={
              voice.isMuted
                ? 'Microphone muted — click to unmute'
                : 'Hands-free mic live — click to mute'
            }
            className="inline-flex items-center justify-center w-11 h-11 rounded-full cursor-pointer transition-colors shrink-0"
            style={{
              backgroundColor: voice.isMuted
                ? 'var(--h-error-container)'
                : voice.isHearingSpeech
                  ? 'var(--h-tertiary)'
                  : 'var(--h-surface-high)',
              color: voice.isMuted
                ? 'var(--h-error)'
                : voice.isHearingSpeech
                  ? 'var(--h-on-tertiary)'
                  : 'var(--h-tertiary)',
              border: voice.isMuted
                ? '1px solid rgba(255, 180, 171, 0.5)'
                : '1px solid rgba(174, 210, 255, 0.4)',
              boxShadow:
                !voice.isMuted && voice.micLive && voice.micLevel > 0.05
                  ? `0 0 ${Math.round(8 + voice.micLevel * 18)}px rgba(174, 210, 255, ${Math.min(0.85, 0.35 + voice.micLevel * 0.5).toFixed(2)})`
                  : undefined,
            }}
          >
            {voice.isMuted ? (
              <MicOff className="w-5 h-5" aria-hidden="true" />
            ) : (
              <Mic className="w-5 h-5" aria-hidden="true" />
            )}
          </button>

          {voice.isSpeaking && (
            <button
              type="button"
              onClick={voice.stopPlayback}
              aria-label="Stop playback"
              title="Stop playback"
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-full text-xs font-bold cursor-pointer shrink-0"
              style={{
                backgroundColor: 'var(--h-error-container)',
                border: '1px solid rgba(255, 180, 171, 0.45)',
                color: 'var(--h-error)',
              }}
            >
              <Square className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
              Stop
            </button>
          )}

          <button
            type="submit"
            disabled={!input.trim() || isThinking}
            aria-label="Transmit message"
            className="inline-flex items-center justify-center gap-2 px-6 py-2.5 rounded-full text-sm font-bold cursor-pointer transition-colors shrink-0 disabled:opacity-45 disabled:cursor-not-allowed"
            style={{
              backgroundColor: 'var(--h-primary)',
              color: 'var(--h-on-primary)',
            }}
          >
            <Zap className="w-4 h-4" aria-hidden="true" />
            <span>Transmit</span>
          </button>
        </form>
      </main>

      {/* Compact Voice ID Panel (Enroll 3 sentences, Re-learn / Forget with confirmation, live score) */}
      {voiceIdPanelOpen && (
        <aside
          aria-label="Voice ID controls"
          className="fixed left-4 top-20 z-30 w-80 max-w-[90vw] rounded-2xl flex flex-col overflow-hidden"
          style={{
            backgroundColor: 'rgba(15, 13, 24, 0.94)',
            border: '1px solid rgba(255, 198, 100, 0.38)',
          }}
        >
          <div
            className="flex items-center justify-between px-4 py-2.5 shrink-0"
            style={{ borderBottom: '1px solid rgba(255, 198, 100, 0.18)' }}
          >
            <span className="hud-font-display text-lg font-semibold" style={{ color: 'var(--h-primary)' }}>
              Voice ID (ONNX)
            </span>
            <button
              type="button"
              onClick={() => {
                setVoiceIdPanelOpen(false);
                setConfirmAction(null);
              }}
              aria-label="Close Voice ID panel"
              className="p-1 rounded-full cursor-pointer"
              style={{ color: 'var(--h-on-surface-variant)' }}
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-3.5 space-y-3 text-xs" style={{ color: 'var(--h-on-surface)' }}>
            <div className="hud-font-mono space-y-1" style={{ color: 'var(--h-on-surface-variant)' }}>
              <div>
                Gate: <span style={{ color: voiceIdEnabled ? 'var(--h-success)' : 'var(--h-primary)' }}>
                  {voiceIdEnabled ? 'ON' : 'OFF (set voice_id_enabled = true)'}
                </span>
              </div>
              <div>
                Enrolled: <span style={{ color: voiceIdStatus?.enrolled ? 'var(--h-success)' : 'var(--h-on-surface)' }}>
                  {voiceIdStatus?.sample_count ?? 0} / {voiceIdStatus?.required_samples ?? 3} samples
                </span>
              </div>
              <div>
                Threshold: <span style={{ color: 'var(--h-tertiary)' }}>
                  {(voiceIdStatus?.threshold ?? 0.65).toFixed(2)}
                </span>
              </div>
              {lastVoiceMatch && (
                <div>
                  Last match:{' '}
                  <span style={{ color: lastVoiceMatch.verified ? 'var(--h-success)' : 'var(--h-error)' }}>
                    {lastVoiceMatch.score.toFixed(3)} ({lastVoiceMatch.reason})
                  </span>
                </div>
              )}
              <div className="pt-2 flex items-center justify-between" style={{ borderTop: '1px solid rgba(174,210,255,0.14)' }}>
                <span>Wake Test Mode:</span>
                <button
                  type="button"
                  onClick={() => setWakeTestMode((v) => !v)}
                  className="px-2.5 py-0.5 rounded-full text-[11px] font-bold cursor-pointer"
                  style={{
                    backgroundColor: wakeTestMode ? 'var(--h-primary)' : 'var(--h-surface-high)',
                    color: wakeTestMode ? 'var(--h-on-primary)' : 'var(--h-tertiary)',
                    border: '1px solid rgba(174,210,255,0.3)',
                  }}
                >
                  {wakeTestMode ? 'ON' : 'OFF'}
                </button>
              </div>
              {lastWakeEvent && (
                <div className="text-[11px] leading-snug">
                  Last wake:{' '}
                  <span style={{ color: lastWakeEvent.detected ? 'var(--h-success)' : 'var(--h-error)' }}>
                    {lastWakeEvent.detected ? 'DETECTED' : 'MISSED'}
                  </span>{' '}
                  · {lastWakeEvent.engine} · {lastWakeEvent.wake_word} · {lastWakeEvent.ms}ms
                </div>
              )}
            </div>

            {voiceIdNotice && (
              <div
                className="px-2.5 py-2 rounded-lg leading-relaxed"
                style={{
                  backgroundColor: 'rgba(32, 30, 42, 0.9)',
                  border: '1px solid rgba(174, 210, 255, 0.25)',
                  color: 'var(--h-tertiary)',
                }}
              >
                {voiceIdNotice}
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={voice.isEnrolling || voice.isMuted}
                onClick={() => void handleEnrollSample(false)}
                className="flex-1 px-3 py-2 rounded-full font-bold cursor-pointer disabled:opacity-45"
                style={{
                  backgroundColor: 'var(--h-primary)',
                  color: 'var(--h-on-primary)',
                }}
              >
                {voice.isEnrolling ? 'Listening…' : 'Record Sample'}
              </button>

              {voice.isEnrolling && (
                <button
                  type="button"
                  onClick={voice.cancelEnrollCapture}
                  className="px-3 py-2 rounded-full font-bold cursor-pointer"
                  style={{
                    backgroundColor: 'var(--h-surface-high)',
                    color: 'var(--h-on-surface)',
                    border: '1px solid rgba(174, 210, 255, 0.3)',
                  }}
                >
                  Cancel
                </button>
              )}
            </div>

            <div className="flex gap-2 pt-1" style={{ borderTop: '1px solid rgba(174, 210, 255, 0.14)' }}>
              {confirmAction === 'relearn' ? (
                <button
                  type="button"
                  onClick={() => void handleEnrollSample(true)}
                  className="flex-1 px-3 py-1.5 rounded-full font-bold cursor-pointer"
                  style={{ backgroundColor: 'var(--h-tertiary)', color: 'var(--h-on-tertiary)' }}
                >
                  Confirm Re-learn
                </button>
              ) : (
                <button
                  type="button"
                  disabled={voice.isEnrolling}
                  onClick={() => setConfirmAction('relearn')}
                  className="flex-1 px-3 py-1.5 rounded-full font-bold cursor-pointer disabled:opacity-45"
                  style={{
                    backgroundColor: 'var(--h-surface-high)',
                    color: 'var(--h-tertiary)',
                    border: '1px solid rgba(174, 210, 255, 0.3)',
                  }}
                >
                  Re-learn
                </button>
              )}

              {confirmAction === 'forget' ? (
                <button
                  type="button"
                  onClick={() => void handleForgetVoice()}
                  className="flex-1 px-3 py-1.5 rounded-full font-bold cursor-pointer"
                  style={{
                    backgroundColor: 'var(--h-error-container)',
                    color: 'var(--h-error)',
                    border: '1px solid rgba(255, 180, 171, 0.5)',
                  }}
                >
                  Confirm Forget
                </button>
              ) : (
                <button
                  type="button"
                  disabled={voice.isEnrolling || (voiceIdStatus?.sample_count ?? 0) === 0}
                  onClick={() => setConfirmAction('forget')}
                  className="flex-1 px-3 py-1.5 rounded-full font-bold cursor-pointer disabled:opacity-45"
                  style={{
                    backgroundColor: 'var(--h-surface-high)',
                    color: 'var(--h-error)',
                    border: '1px solid rgba(255, 180, 171, 0.3)',
                  }}
                >
                  Forget
                </button>
              )}
            </div>

            <p className="text-[11px] leading-snug" style={{ color: 'var(--h-on-surface-variant)' }}>
              Stores only a numeric embedding outside Git. Audio is never saved. Typed chat always works.
            </p>
          </div>
        </aside>
      )}

      {/* Slim Hideable Right Transcript Drawer */}
      {transcriptOpen && (
        <aside
          aria-label="Conversation transcript"
          className="fixed right-4 top-20 bottom-20 z-30 w-80 max-w-[90vw] rounded-2xl flex flex-col overflow-hidden"
          style={{
            backgroundColor: 'rgba(15, 13, 24, 0.9)',
            border: '1px solid rgba(174, 210, 255, 0.35)',
          }}
        >
          <div
            className="flex items-center justify-between px-4 py-2.5 shrink-0"
            style={{ borderBottom: '1px solid rgba(174, 210, 255, 0.18)' }}
          >
            <span
              className="hud-font-display text-lg font-semibold"
              style={{ color: 'var(--h-primary)' }}
            >
              Transcript
            </span>
            <button
              type="button"
              onClick={() => setTranscriptOpen(false)}
              aria-label="Hide transcript"
              className="p-1 rounded-full cursor-pointer"
              style={{ color: 'var(--h-on-surface-variant)' }}
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div ref={scrollRef} className="hud-scroll flex-1 overflow-y-auto px-3 py-3 space-y-2.5">
            {messages.length === 0 ? (
              <p className="text-xs leading-relaxed" style={{ color: 'var(--h-on-surface-variant)' }}>
                No messages yet. Type below or click the microphone to speak.
              </p>
            ) : (
              messages.map((msg) => (
                <div
                  key={msg.id}
                  className="rounded-xl px-3 py-2 text-xs leading-relaxed"
                  style={
                    msg.role === 'user'
                      ? {
                          backgroundColor: 'rgba(4, 97, 162, 0.28)',
                          border: '1px solid rgba(174, 210, 255, 0.25)',
                          marginLeft: '1rem',
                        }
                      : {
                          backgroundColor: 'rgba(32, 30, 42, 0.85)',
                          border: '1px solid rgba(255, 198, 100, 0.18)',
                          marginRight: '0.5rem',
                        }
                  }
                >
                  <div
                    className="hud-font-mono text-[10px] uppercase tracking-wider mb-1"
                    style={{
                      color: msg.role === 'user' ? 'var(--h-tertiary)' : 'var(--h-primary)',
                    }}
                  >
                    {msg.role === 'user' ? 'You' : assistantName}
                  </div>
                  <div className="prose prose-invert prose-sm max-w-none break-words text-xs">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {msg.content || (isThinking ? '…' : '')}
                    </ReactMarkdown>
                  </div>
                </div>
              ))
            )}
          </div>

          {(lastDelayMs !== null || lastFirstAudioMs !== null) && (
            <div
              className="hud-font-mono text-[10px] px-3 py-1.5 flex items-center justify-between shrink-0"
              style={{
                borderTop: '1px solid rgba(174, 210, 255, 0.15)',
                color: 'var(--h-on-surface-variant)',
              }}
            >
              <span>{lastDelayMs !== null ? `1st token: ${(lastDelayMs / 1000).toFixed(2)}s` : ''}</span>
              <span>{lastFirstAudioMs !== null ? `1st audio: ${(lastFirstAudioMs / 1000).toFixed(2)}s` : ''}</span>
            </div>
          )}
        </aside>
      )}

      {/* Phase 8 Health Panel, Safe Backups & Start with Windows */}
      {finishingPanelOpen && <FinishingPanel onClose={() => setFinishingPanelOpen(false)} />}

      {/* Phase 7 Connections: Google Calendar, Gmail (read/draft only) & Telegram */}
      {connectionsPanelOpen && <ConnectionsPanel onClose={() => setConnectionsPanelOpen(false)} />}

      {/* Phase 6 Tools, Info Panels, Allowed Folders, Study & Approval Cards */}
      {toolsPanelOpen && <ToolsPanel onClose={() => setToolsPanelOpen(false)} />}

      {/* Local Memory, Notes, Reminders & Profile Panel (Phase 5) */}
      {dailyPanelOpen && (
        <DailyPanel language={replyLanguage} onClose={() => setDailyPanelOpen(false)} />
      )}

      {/* Provider & API Key Settings Modal */}
      {providerModalOpen && (
        <ProviderSettingsModal
          onClose={() => {
            setProviderModalOpen(false);
            void refreshStatus();
          }}
          onActiveChange={(active) => {
            setChatSource(active.is_cloud ? 'cloud' : 'local');
            setActiveProviderName(active.provider);
            if (active.model) setModelName(active.model);
          }}
        />
      )}

      {/* Slim Bottom Status Bar matching code.html (real status only) */}
      <footer
        className="relative z-10 w-full shrink-0"
        style={{
          borderTop: '1px solid rgba(174, 210, 255, 0.2)',
          backgroundColor: 'rgba(15, 13, 24, 0.92)',
        }}
      >
        <div className="w-full px-6 py-2 flex items-center justify-between gap-4">
          <span className="hud-font-mono text-xs" style={{ color: 'var(--h-tertiary)' }}>
            LOCAL • 127.0.0.1
          </span>
          <span className="hud-font-mono text-xs" style={{ color: 'var(--h-on-surface-variant)' }}>
            {sttAvailable && ttsAvailable
              ? 'WHISPER + PIPER READY'
              : sttAvailable === false || ttsAvailable === false
                ? 'SPEECH DEGRADED'
                : 'CHECKING SPEECH'}
          </span>
        </div>
      </footer>
    </div>
  );
};
