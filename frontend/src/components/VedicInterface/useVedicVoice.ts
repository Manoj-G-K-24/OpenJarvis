import { useCallback, useEffect, useRef, useState } from 'react';
import { synthesizeSpeech, transcribeAudio } from '../../lib/api';

const TARGET_SAMPLE_RATE = 16000;
const MIN_SPEECH_THRESHOLD = 0.018;
const NOISE_FLOOR_MULTIPLIER = 2.6;
const MIN_SPEECH_DURATION_MS = 320;
const MIN_ACTIVE_FRAMES = 2; // ignore single-frame clicks/pops
const PRE_ROLL_CHUNKS = 3; // keep audio before speech onset so first syllable isn't clipped
const MAX_RECORD_MS = 30000;
const RESUME_COOLDOWN_MS = 350; // avoid trailing speaker echo
const AWAKE_TIMEOUT_MS = 12000; // return to waiting if nothing asked after wake phrase

export type WakePhase = 'disabled' | 'waiting' | 'awake';

function formatWakeLabel(wakeWord: string): string {
  const words = (wakeWord || 'hey_jarvis')
    .replace(/[_-]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  return words.map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

function stripWakePhrase(transcript: string, wakeWord: string): string {
  const words = (wakeWord || 'hey_jarvis')
    .replace(/[_-]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return transcript.trim();
  const escaped = words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[\\s,.-]+');
  const fullRe = new RegExp(`^\\s*${escaped}[\\s,.:;!?-]*`, 'i');
  let cleaned = transcript.replace(fullRe, '').trim();
  if (cleaned === transcript.trim() && words.length > 1) {
    // Also tolerate Whisper transcribing slight variants like "hey, jarvis" or just "jarvis"
    const tail = words[words.length - 1].replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const tailRe = new RegExp(`^\\s*(?:hey[\\s,]+)?${tail}[\\s,.:;!?-]*`, 'i');
    cleaned = transcript.replace(tailRe, '').trim();
  }
  return cleaned;
}

function floatTo16BitPCM(samples: Float32Array): Int16Array {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function downsample(buffer: Float32Array, fromRate: number, toRate: number): Float32Array {
  if (fromRate === toRate) return buffer;
  const ratio = fromRate / toRate;
  const length = Math.round(buffer.length / ratio);
  const result = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(buffer.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j += 1) {
      sum += buffer[j];
      count += 1;
    }
    result[i] = count > 0 ? sum / count : 0;
  }
  return result;
}

function encodeWav(chunks: Float32Array[], sampleRate: number): Blob {
  let total = 0;
  for (const c of chunks) total += c.length;
  const merged = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  const pcm = floatTo16BitPCM(merged);
  const wav = new ArrayBuffer(44 + pcm.length * 2);
  const view = new DataView(wav);

  const writeString = (pos: number, str: string) => {
    for (let i = 0; i < str.length; i += 1) view.setUint8(pos + i, str.charCodeAt(i));
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + pcm.length * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, pcm.length * 2, true);

  let p = 44;
  for (let i = 0; i < pcm.length; i += 1, p += 2) {
    view.setInt16(p, pcm[i], true);
  }
  return new Blob([wav], { type: 'audio/wav' });
}

interface UseVedicVoiceOptions {
  silenceSeconds: number;
  isThinking: boolean;
  sttAvailable: boolean | null;
  wakeWordEnabled: boolean;
  wakeWord: string;
  onTranscript: (text: string, timings: { sttMs: number; eosAt: number }) => void;
  onError: (message: string) => void;
  onFirstAudio?: (msFromEosOrSend: number) => void;
}

/**
 * Hands-free continuous local voice loop with optional offline wake-word gating.
 * - When wakeWordEnabled is true:
 *   1. Shows "Waiting for Hey Jarvis" and ignores unrelated speech/noise via /v1/speech/wake/detect.
 *   2. Works both when pausing after "Hey Jarvis" AND when asking in one breath.
 *   3. Takes one question, answers aloud, then returns to waiting.
 * - Never listens while thinking, transcribing, or speaking (+350 ms cooldown).
 * - Local faster-whisper, Piper, and openWakeWord only; zero saved recordings.
 */
export function useVedicVoice({
  silenceSeconds,
  isThinking,
  sttAvailable,
  wakeWordEnabled,
  wakeWord,
  onTranscript,
  onError,
  onFirstAudio,
}: UseVedicVoiceOptions) {
  const [isMuted, setIsMuted] = useState(false);
  const [micLive, setMicLive] = useState(false);
  const [isHearingSpeech, setIsHearingSpeech] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [isAwake, setIsAwake] = useState(false);
  const [micLevel, setMicLevel] = useState(0);

  const isMutedRef = useRef(isMuted);
  isMutedRef.current = isMuted;
  const isThinkingRef = useRef(isThinking);
  isThinkingRef.current = isThinking;
  const isTranscribingRef = useRef(isTranscribing);
  isTranscribingRef.current = isTranscribing;
  const isSpeakingRef = useRef(isSpeaking);
  isSpeakingRef.current = isSpeaking;
  const silenceSecondsRef = useRef(silenceSeconds);
  silenceSecondsRef.current = silenceSeconds;
  const sttAvailableRef = useRef(sttAvailable);
  sttAvailableRef.current = sttAvailable;
  const wakeEnabledRef = useRef(wakeWordEnabled);
  wakeEnabledRef.current = wakeWordEnabled;
  const wakeWordRef = useRef(wakeWord);
  wakeWordRef.current = wakeWord;
  const isAwakeRef = useRef(isAwake);
  isAwakeRef.current = isAwake;
  const awakeTimerRef = useRef<number | null>(null);

  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;
  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;
  const onFirstAudioRef = useRef(onFirstAudio);
  onFirstAudioRef.current = onFirstAudio;

  const micCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const preRollRef = useRef<Float32Array[]>([]);
  const utteranceChunksRef = useRef<Float32Array[]>([]);
  const activeFramesRef = useRef(0);
  const speechActiveRef = useRef(false);
  const speechStartAtRef = useRef(0);
  const lastSpeechAtRef = useRef(0);
  const noiseFloorRef = useRef(0.006);
  const cooldownUntilRef = useRef(0);
  const lastLevelUpdateRef = useRef(0);

  const playCtxRef = useRef<AudioContext | null>(null);
  const currentSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const currentAbortRef = useRef<AbortController | null>(null);
  const ttsQueueRef = useRef<Array<{ text: string; turnId: number }>>([]);
  const ttsPlayingRef = useRef(false);
  const turnIdRef = useRef(0);
  const turnRefTimeRef = useRef<number | null>(null);
  const firstAudioReportedRef = useRef(false);

  const clearAwakeTimer = useCallback(() => {
    if (awakeTimerRef.current !== null) {
      window.clearTimeout(awakeTimerRef.current);
      awakeTimerRef.current = null;
    }
  }, []);

  const returnToWaiting = useCallback(() => {
    clearAwakeTimer();
    isAwakeRef.current = false;
    setIsAwake(false);
  }, [clearAwakeTimer]);

  const enterAwake = useCallback(() => {
    clearAwakeTimer();
    isAwakeRef.current = true;
    setIsAwake(true);
    awakeTimerRef.current = window.setTimeout(() => {
      if (!isThinkingRef.current && !isSpeakingRef.current && !isTranscribingRef.current) {
        isAwakeRef.current = false;
        setIsAwake(false);
      }
    }, AWAKE_TIMEOUT_MS);
  }, [clearAwakeTimer]);

  const resetUtterance = useCallback(() => {
    utteranceChunksRef.current = [];
    activeFramesRef.current = 0;
    speechActiveRef.current = false;
    speechStartAtRef.current = 0;
    lastSpeechAtRef.current = 0;
    setIsHearingSpeech(false);
  }, []);

  const unlockAudio = useCallback(() => {
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) return;
      if (!playCtxRef.current || playCtxRef.current.state === 'closed') {
        playCtxRef.current = new AudioCtx();
      }
      if (playCtxRef.current.state === 'suspended') {
        void playCtxRef.current.resume().catch(() => {});
      }
    } catch {
      /* handled on playback */
    }
  }, []);

  useEffect(() => {
    const unlockOnGesture = () => unlockAudio();
    window.addEventListener('pointerdown', unlockOnGesture, { once: true });
    window.addEventListener('keydown', unlockOnGesture, { once: true });
    return () => {
      window.removeEventListener('pointerdown', unlockOnGesture);
      window.removeEventListener('keydown', unlockOnGesture);
    };
  }, [unlockAudio]);

  const stopPlayback = useCallback(() => {
    turnIdRef.current += 1;
    ttsQueueRef.current = [];
    if (currentAbortRef.current) {
      currentAbortRef.current.abort();
      currentAbortRef.current = null;
    }
    if (currentSourceRef.current) {
      currentSourceRef.current.onended = null;
      try {
        currentSourceRef.current.stop();
      } catch {
        /* already stopped */
      }
      try {
        currentSourceRef.current.disconnect();
      } catch {
        /* ignore */
      }
      currentSourceRef.current = null;
    }
    ttsPlayingRef.current = false;
    cooldownUntilRef.current = performance.now() + RESUME_COOLDOWN_MS;
    setIsSpeaking(false);
    returnToWaiting();
  }, [returnToWaiting]);

  const playWavBlob = useCallback(async (blob: Blob, turnId: number): Promise<void> => {
    const arrayBuffer = await blob.arrayBuffer();
    if (turnId !== turnIdRef.current) return;

    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) {
      throw new Error('Web Audio API is not supported in this browser.');
    }
    if (!playCtxRef.current || playCtxRef.current.state === 'closed') {
      playCtxRef.current = new AudioCtx();
    }
    const ctx = playCtxRef.current;
    if (ctx.state === 'suspended') {
      await ctx.resume();
    }
    if (ctx.state === 'suspended') {
      throw new Error(
        'Audio playback was blocked by the browser. Click anywhere on the page once to allow audio.',
      );
    }

    const decoded = await ctx.decodeAudioData(arrayBuffer.slice(0));
    if (turnId !== turnIdRef.current) return;

    await new Promise<void>((resolve) => {
      const source = ctx.createBufferSource();
      source.buffer = decoded;
      source.connect(ctx.destination);
      currentSourceRef.current = source;

      source.onended = () => {
        if (currentSourceRef.current === source) currentSourceRef.current = null;
        resolve();
      };

      if (!firstAudioReportedRef.current && turnRefTimeRef.current !== null) {
        firstAudioReportedRef.current = true;
        onFirstAudioRef.current?.(performance.now() - turnRefTimeRef.current);
      }

      source.start(0);
    });
  }, []);

  const pumpTtsQueue = useCallback(async () => {
    if (ttsPlayingRef.current) return;
    ttsPlayingRef.current = true;

    while (ttsQueueRef.current.length > 0) {
      const next = ttsQueueRef.current.shift()!;
      if (next.turnId !== turnIdRef.current) continue;

      const ac = new AbortController();
      currentAbortRef.current = ac;
      setIsSpeaking(true);

      try {
        const blob = await synthesizeSpeech(next.text, { signal: ac.signal });
        if (next.turnId !== turnIdRef.current) break;
        if (!blob || blob.size === 0) {
          throw new Error('Piper returned empty audio.');
        }
        await playWavBlob(blob, next.turnId);
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') break;
        if (next.turnId !== turnIdRef.current) break;
        const msg =
          err instanceof Error
            ? `Voice playback error: ${err.message}`
            : 'Voice playback error.';
        console.error('[VedicVoice]', msg, err);
        onErrorRef.current(msg);
        break;
      } finally {
        if (currentAbortRef.current === ac) currentAbortRef.current = null;
      }
    }

    ttsPlayingRef.current = false;
    cooldownUntilRef.current = performance.now() + RESUME_COOLDOWN_MS;
    setIsSpeaking(false);
    // After answering one question aloud, return to waiting for wake word.
    returnToWaiting();
  }, [playWavBlob, returnToWaiting]);

  const startSpeechTurn = useCallback(
    (refTimeMs: number) => {
      turnIdRef.current += 1;
      ttsQueueRef.current = [];
      turnRefTimeRef.current = refTimeMs;
      firstAudioReportedRef.current = false;
      clearAwakeTimer();
      return turnIdRef.current;
    },
    [clearAwakeTimer],
  );

  const enqueueSentence = useCallback(
    (text: string, turnId: number) => {
      const cleaned = text.trim();
      if (!cleaned || turnId !== turnIdRef.current) return;
      ttsQueueRef.current.push({ text: cleaned, turnId });
      void pumpTtsQueue();
    },
    [pumpTtsQueue],
  );

  const checkWakeWord = useCallback(async (wavBlob: Blob): Promise<boolean> => {
    try {
      const res = await fetch('/v1/speech/wake/detect', {
        method: 'POST',
        headers: { 'Content-Type': 'audio/wav' },
        body: wavBlob,
      });
      if (!res.ok) return false;
      const data = (await res.json()) as { detected?: boolean };
      return Boolean(data.detected);
    } catch {
      return false;
    }
  }, []);

  const processUtterance = useCallback(
    async (chunks: Float32Array[], eosAt: number, speechMs: number) => {
      if (chunks.length === 0 || speechMs < MIN_SPEECH_DURATION_MS) return;
      if (sttAvailableRef.current === false) return;

      const wavBlob = encodeWav(chunks, TARGET_SAMPLE_RATE);
      setIsTranscribing(true);
      const t0 = performance.now();

      try {
        // Wake-word gate: when enabled and waiting, score with openWakeWord first.
        if (wakeEnabledRef.current && !isAwakeRef.current) {
          const detected = await checkWakeWord(wavBlob);
          if (!detected) {
            return; // silently keep waiting for "Hey Jarvis"
          }
          // Wake phrase detected! Transcribe the same clip in case the user asked in one breath.
          const res = await transcribeAudio(wavBlob, 'recording.wav', { language: 'en' });
          const sttMs = performance.now() - t0;
          const question = stripWakePhrase((res.text || '').trim(), wakeWordRef.current);
          if (question.length >= 2) {
            // One-breath: "Hey Jarvis, what time is it?" -> answer immediately, then wait again.
            returnToWaiting();
            onTranscriptRef.current(question, { sttMs, eosAt });
          } else {
            // Pause after "Hey Jarvis": stay awake for the next utterance.
            enterAwake();
          }
          return;
        }

        // Awake (or wake word disabled): transcribe one question and send to chat.
        const res = await transcribeAudio(wavBlob, 'recording.wav', { language: 'en' });
        const sttMs = performance.now() - t0;
        const text = (res.text || '').trim();
        if (text) {
          returnToWaiting();
          onTranscriptRef.current(text, { sttMs, eosAt });
        }
      } catch (err) {
        const msg =
          err instanceof Error
            ? `Local speech error: ${err.message}`
            : 'Local speech error.';
        console.error('[VedicVoice]', msg, err);
        onErrorRef.current(msg);
      } finally {
        cooldownUntilRef.current = performance.now() + RESUME_COOLDOWN_MS;
        setIsTranscribing(false);
      }
    },
    [checkWakeWord, enterAwake, returnToWaiting],
  );

  const cleanupMic = useCallback(() => {
    clearAwakeTimer();
    resetUtterance();
    preRollRef.current = [];
    if (processorRef.current) {
      processorRef.current.onaudioprocess = null;
      try {
        processorRef.current.disconnect();
      } catch {
        /* ignore */
      }
      processorRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (micCtxRef.current) {
      void micCtxRef.current.close().catch(() => {});
      micCtxRef.current = null;
    }
    setMicLive(false);
    setMicLevel(0);
  }, [clearAwakeTimer, resetUtterance]);

  const startHandsFreeMic = useCallback(async () => {
    if (micCtxRef.current || isMutedRef.current) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      onErrorRef.current('Microphone is not supported in this browser.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (isMutedRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }

      const ctx = new AudioContext();
      if (ctx.state === 'suspended') {
        void ctx.resume().catch(() => {});
      }
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);

      streamRef.current = stream;
      micCtxRef.current = ctx;
      processorRef.current = processor;

      processor.onaudioprocess = (event) => {
        const input = event.inputBuffer.getChannelData(0);
        event.outputBuffer.getChannelData(0).fill(0);

        const now = performance.now();
        const paused =
          isMutedRef.current ||
          isThinkingRef.current ||
          isTranscribingRef.current ||
          isSpeakingRef.current ||
          now < cooldownUntilRef.current;

        if (paused) {
          if (speechActiveRef.current) resetUtterance();
          return;
        }

        let sumSq = 0;
        for (let i = 0; i < input.length; i += 1) sumSq += input[i] * input[i];
        const rms = Math.sqrt(sumSq / input.length);

        if (now - lastLevelUpdateRef.current > 80) {
          lastLevelUpdateRef.current = now;
          setMicLevel(Math.min(1, rms * 12));
        }

        const down = downsample(input, ctx.sampleRate, TARGET_SAMPLE_RATE);
        const threshold = Math.max(
          MIN_SPEECH_THRESHOLD,
          noiseFloorRef.current * NOISE_FLOOR_MULTIPLIER,
        );

        if (!speechActiveRef.current) {
          preRollRef.current.push(down);
          if (preRollRef.current.length > PRE_ROLL_CHUNKS) preRollRef.current.shift();

          if (rms > threshold) {
            activeFramesRef.current += 1;
            if (activeFramesRef.current >= MIN_ACTIVE_FRAMES) {
              speechActiveRef.current = true;
              speechStartAtRef.current = now;
              lastSpeechAtRef.current = now;
              utteranceChunksRef.current = [...preRollRef.current];
              setIsHearingSpeech(true);
            }
          } else {
            activeFramesRef.current = 0;
            noiseFloorRef.current = noiseFloorRef.current * 0.96 + rms * 0.04;
          }
          return;
        }

        utteranceChunksRef.current.push(down);
        if (rms > threshold * 0.85) {
          lastSpeechAtRef.current = now;
        }

        const silenceMs = Math.max(500, silenceSecondsRef.current * 1000);
        const silentFor = now - lastSpeechAtRef.current;
        const totalFor = now - speechStartAtRef.current;

        if (silentFor >= silenceMs || totalFor >= MAX_RECORD_MS) {
          const captured = utteranceChunksRef.current;
          const eosAt = lastSpeechAtRef.current;
          const speechMs = Math.max(0, eosAt - speechStartAtRef.current);
          resetUtterance();
          void processUtterance(captured, eosAt, speechMs);
        }
      };

      source.connect(processor);
      processor.connect(ctx.destination);
      setMicLive(true);
    } catch (err) {
      cleanupMic();
      const msg =
        err instanceof Error
          ? `Microphone unavailable: ${err.message}`
          : 'Microphone access denied or unavailable.';
      console.error('[VedicVoice]', msg, err);
      onErrorRef.current(msg);
    }
  }, [cleanupMic, processUtterance, resetUtterance]);

  useEffect(() => {
    if (isMuted) {
      cleanupMic();
    } else {
      void startHandsFreeMic();
    }
  }, [isMuted, cleanupMic, startHandsFreeMic]);

  useEffect(() => {
    return () => {
      cleanupMic();
      stopPlayback();
      if (playCtxRef.current && playCtxRef.current.state !== 'closed') {
        void playCtxRef.current.close().catch(() => {});
        playCtxRef.current = null;
      }
    };
  }, [cleanupMic, stopPlayback]);

  const toggleMute = useCallback(() => {
    unlockAudio();
    setIsMuted((prev) => !prev);
  }, [unlockAudio]);

  const wakePhase: WakePhase = !wakeWordEnabled
    ? 'disabled'
    : isAwake
      ? 'awake'
      : 'waiting';

  return {
    isMuted,
    micLive,
    isHearingSpeech,
    isTranscribing,
    isSpeaking,
    isAwake,
    wakePhase,
    wakeDisplayName: formatWakeLabel(wakeWord),
    micLevel,
    toggleMute,
    stopPlayback,
    startSpeechTurn,
    enqueueSentence,
    unlockAudio,
  };
}
