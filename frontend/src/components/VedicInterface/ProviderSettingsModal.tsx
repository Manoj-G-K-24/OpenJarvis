import React, { useCallback, useEffect, useState } from 'react';
import { X, KeyRound, CheckCircle2, AlertCircle, Trash2, Cloud, Cpu } from 'lucide-react';

export interface ProviderInfo {
  id: string;
  label: string;
  kind: 'llm' | 'voice';
  requires_key: boolean;
  configured: boolean;
  masked_key: string;
  encrypted: boolean;
  selected_model: string;
  models: string[];
  is_active: boolean;
  free_tier_note: string;
}

interface ProviderSettingsModalProps {
  onClose: () => void;
  onActiveChange?: (active: { provider: string; is_cloud: boolean; model: string }) => void;
}

export const ProviderSettingsModal: React.FC<ProviderSettingsModalProps> = ({
  onClose,
  onActiveChange,
}) => {
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [modelDrafts, setModelDrafts] = useState<Record<string, string>>({});
  const [statusMap, setStatusMap] = useState<Record<string, { ok: boolean; msg: string }>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [voiceSettings, setVoiceSettings] = useState<{
    reply_language: 'en' | 'kn';
    tts_mode: 'auto' | 'elevenlabs' | 'gemini' | 'piper';
    stt_mode: 'auto' | 'gemini' | 'local';
    gemini_voice: string;
    available_voices: string[];
    elevenlabs_voice_id: string;
    elevenlabs_voice_name: string;
  }>({
    reply_language: 'en',
    tts_mode: 'auto',
    stt_mode: 'auto',
    gemini_voice: 'Charon',
    available_voices: ['Charon', 'Orus', 'Puck', 'Fenrir', 'Enceladus'],
    elevenlabs_voice_id: '',
    elevenlabs_voice_name: '',
  });
  const [elCredits, setElCredits] = useState<{
    ok: boolean;
    tier?: string;
    used?: number;
    limit?: number;
    remaining?: number;
    low_credits?: boolean;
    warning?: string;
    message?: string;
  } | null>(null);
  const [elVoices, setElVoices] = useState<
    Array<{
      voice_id: string;
      name: string;
      accent?: string;
      age?: string;
      description?: string;
      preview_url?: string;
    }>
  >([]);
  const [elVoicesMsg, setElVoicesMsg] = useState<string>('');
  const [previewAudio, setPreviewAudio] = useState<HTMLAudioElement | null>(null);

  const load = useCallback(async () => {
    try {
      const [res, vsRes, elCredRes, elVoicesRes] = await Promise.all([
        fetch('/v1/providers'),
        fetch('/v1/providers/voice-settings').catch(() => null),
        fetch('/v1/providers/elevenlabs/credits').catch(() => null),
        fetch('/v1/providers/elevenlabs/voices').catch(() => null),
      ]);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const list = (data.providers || []) as ProviderInfo[];
      setProviders(list);
      const nextModels: Record<string, string> = {};
      for (const p of list) nextModels[p.id] = p.selected_model;
      setModelDrafts(nextModels);
      if (data.active && onActiveChange) {
        onActiveChange(data.active);
      }
      if (vsRes && vsRes.ok) {
        const vs = await vsRes.json();
        setVoiceSettings((prev) => ({ ...prev, ...vs }));
      }
      if (elCredRes && elCredRes.ok) {
        setElCredits(await elCredRes.json());
      }
      if (elVoicesRes && elVoicesRes.ok) {
        const vd = await elVoicesRes.json();
        if (vd.ok) {
          setElVoices(vd.voices || []);
          setElVoicesMsg('');
        } else {
          setElVoices([]);
          setElVoicesMsg(vd.message || '');
        }
      }
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load providers.');
    }
  }, [onActiveChange]);

  const handlePreviewVoice = (previewUrl?: string) => {
    if (!previewUrl) return;
    if (previewAudio) {
      previewAudio.pause();
    }
    const audio = new Audio(previewUrl);
    setPreviewAudio(audio);
    void audio.play().catch(() => {});
  };

  const updateVoiceSettings = async (patch: Partial<typeof voiceSettings>) => {
    const next = { ...voiceSettings, ...patch };
    setVoiceSettings(next);
    await fetch('/v1/providers/voice-settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }).catch(() => {});
  };

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async (p: ProviderInfo) => {
    setBusyId(p.id);
    try {
      const res = await fetch(`/v1/providers/${p.id}/key`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: keyDrafts[p.id] || '',
          model: modelDrafts[p.id] || p.selected_model,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatusMap((s) => ({ ...s, [p.id]: { ok: false, msg: data.detail || 'Save failed' } }));
        return;
      }
      setKeyDrafts((d) => ({ ...d, [p.id]: '' }));
      setStatusMap((s) => ({ ...s, [p.id]: { ok: true, msg: 'Saved (encrypted locally).' } }));
      await load();
    } finally {
      setBusyId(null);
    }
  };

  const handleTest = async (p: ProviderInfo) => {
    setBusyId(p.id);
    try {
      const res = await fetch(`/v1/providers/${p.id}/test`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatusMap((s) => ({ ...s, [p.id]: { ok: false, msg: data.detail || 'Test failed' } }));
        return;
      }
      setStatusMap((s) => ({
        ...s,
        [p.id]: { ok: Boolean(data.ok), msg: data.message || (data.ok ? 'Connected' : 'Failed') },
      }));
    } finally {
      setBusyId(null);
    }
  };

  const handleUse = async (p: ProviderInfo) => {
    setBusyId(p.id);
    try {
      const res = await fetch(`/v1/providers/${p.id}/use`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: modelDrafts[p.id] || p.selected_model }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatusMap((s) => ({ ...s, [p.id]: { ok: false, msg: data.detail || 'Could not activate' } }));
        return;
      }
      setStatusMap((s) => ({ ...s, [p.id]: { ok: true, msg: `Active: ${p.label}` } }));
      await load();
    } finally {
      setBusyId(null);
    }
  };

  const handleRemove = async (p: ProviderInfo) => {
    setBusyId(p.id);
    try {
      const res = await fetch(`/v1/providers/${p.id}/key`, { method: 'DELETE' });
      if (!res.ok) {
        setStatusMap((s) => ({ ...s, [p.id]: { ok: false, msg: 'Remove failed' } }));
        return;
      }
      setStatusMap((s) => ({ ...s, [p.id]: { ok: true, msg: 'Key removed.' } }));
      await load();
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ backgroundColor: 'rgba(10, 8, 18, 0.78)' }}
      role="dialog"
      aria-modal="true"
      aria-label="Provider & API Key Settings"
    >
      <div
        className="w-full max-w-3xl max-h-[86vh] flex flex-col rounded-2xl overflow-hidden"
        style={{
          backgroundColor: '#14121d',
          border: '1px solid rgba(174, 210, 255, 0.35)',
          color: '#e6e0f0',
        }}
      >
        <div
          className="flex items-center justify-between px-5 py-3.5 shrink-0"
          style={{ borderBottom: '1px solid rgba(174, 210, 255, 0.2)' }}
        >
          <div className="flex items-center gap-2.5">
            <KeyRound className="w-4 h-4" style={{ color: '#ffc664' }} />
            <h2 className="hud-font-display text-xl font-semibold" style={{ color: '#ffc664' }}>
              Brain &amp; Voice Providers
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close provider settings"
            className="p-1.5 rounded-full cursor-pointer"
            style={{ color: '#d4c4af' }}
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="hud-scroll flex-1 overflow-y-auto p-5 space-y-3">
          <p className="text-xs leading-relaxed" style={{ color: '#d4c4af' }}>
            Keys are encrypted locally (Windows DPAPI) in{' '}
            <code className="hud-font-mono">~/.openjarvis/provider_keys.json</code> and never committed or
            returned to the browser. Gemini free tier is the recommended default; local Ollama is the automatic
            fallback on errors or rate limits.
          </p>

          {loadError && (
            <div className="text-xs px-3 py-2 rounded-lg" style={{ backgroundColor: 'rgba(147,0,10,0.4)', color: '#ffb4ab' }}>
              {loadError}
            </div>
          )}

          <div
            className="rounded-xl p-3.5 space-y-2.5"
            style={{ backgroundColor: '#1c1a25', border: '1px solid rgba(255, 198, 100, 0.35)' }}
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold" style={{ color: '#ffc664' }}>
                Language &amp; Male Voice (Phase 2)
              </span>
              <span className="hud-font-mono text-[10px]" style={{ color: '#d4c4af' }}>
                Gemini TTS → Piper fallback
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <label className="flex items-center gap-1.5">
                <span style={{ color: '#d4c4af' }}>Language:</span>
                <select
                  value={voiceSettings.reply_language}
                  onChange={(e) => void updateVoiceSettings({ reply_language: e.target.value as 'en' | 'kn' })}
                  className="rounded-lg px-2 py-1 text-xs outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
                >
                  <option value="en">English</option>
                  <option value="kn">Kannada (ಕನ್ನಡ)</option>
                </select>
              </label>
              <label className="flex items-center gap-1.5">
                <span style={{ color: '#d4c4af' }}>Voice:</span>
                <select
                  value={voiceSettings.gemini_voice}
                  onChange={(e) => void updateVoiceSettings({ gemini_voice: e.target.value })}
                  className="rounded-lg px-2 py-1 text-xs outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
                >
                  {voiceSettings.available_voices.map((v) => (
                    <option key={v} value={v}>{v}</option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-1.5">
                <span style={{ color: '#d4c4af' }}>TTS:</span>
                <select
                  value={voiceSettings.tts_mode}
                  onChange={(e) => void updateVoiceSettings({ tts_mode: e.target.value as 'auto' | 'elevenlabs' | 'gemini' | 'piper' })}
                  className="rounded-lg px-2 py-1 text-xs outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
                >
                  <option value="auto">Auto (ElevenLabs v3 → Gemini → text for KN; Piper for EN)</option>
                  <option value="elevenlabs">ElevenLabs v3 first</option>
                  <option value="gemini">Gemini Male Voice</option>
                  <option value="piper">Local Piper (English only)</option>
                </select>
              </label>
              <label className="flex items-center gap-1.5">
                <span style={{ color: '#d4c4af' }}>STT:</span>
                <select
                  value={voiceSettings.stt_mode}
                  onChange={(e) => void updateVoiceSettings({ stt_mode: e.target.value as 'auto' | 'gemini' | 'local' })}
                  className="rounded-lg px-2 py-1 text-xs outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
                >
                  <option value="auto">Auto (Gemini for KN, Whisper for EN)</option>
                  <option value="gemini">Gemini (EN + KN mixed)</option>
                  <option value="local">Local Whisper Only</option>
                </select>
              </label>
            </div>

            <div className="pt-2 space-y-2" style={{ borderTop: '1px solid rgba(174,210,255,0.14)' }}>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-bold" style={{ color: '#aed2ff' }}>
                  ElevenLabs v3 Male Voice &amp; Free Credits
                </span>
                {elCredits?.ok ? (
                  <span
                    className="hud-font-mono text-[11px] px-2 py-0.5 rounded-full"
                    style={{
                      backgroundColor: elCredits.low_credits ? 'rgba(147,0,10,0.45)' : 'rgba(16,185,129,0.18)',
                      color: elCredits.low_credits ? '#ffb4ab' : '#6ee7b7',
                    }}
                  >
                    {(elCredits.remaining ?? 0).toLocaleString()} / {(elCredits.limit ?? 0).toLocaleString()} credits left
                  </span>
                ) : (
                  <span className="text-[11px]" style={{ color: '#ffb4ab' }}>
                    {elCredits?.message || 'Save sk_... key to view credits'}
                  </span>
                )}
              </div>

              {elCredits?.warning && (
                <div className="text-[11px] px-2.5 py-1.5 rounded-lg" style={{ backgroundColor: 'rgba(147,0,10,0.35)', color: '#ffb4ab' }}>
                  {elCredits.warning}
                </div>
              )}

              {elVoices.length > 0 ? (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <select
                    value={voiceSettings.elevenlabs_voice_id}
                    onChange={(e) => {
                      const picked = elVoices.find((v) => v.voice_id === e.target.value);
                      void updateVoiceSettings({
                        elevenlabs_voice_id: e.target.value,
                        elevenlabs_voice_name: picked?.name || '',
                      });
                    }}
                    className="flex-1 min-w-[200px] rounded-lg px-2 py-1 text-xs outline-none"
                    style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
                  >
                    <option value="">Select a male voice…</option>
                    {elVoices.map((v) => (
                      <option key={v.voice_id} value={v.voice_id}>
                        {v.name}{v.accent ? ` (${v.accent})` : ''}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!elVoices.find((v) => v.voice_id === voiceSettings.elevenlabs_voice_id)?.preview_url}
                    onClick={() =>
                      handlePreviewVoice(
                        elVoices.find((v) => v.voice_id === voiceSettings.elevenlabs_voice_id)?.preview_url,
                      )
                    }
                    className="px-3 py-1 rounded-full text-xs font-bold cursor-pointer disabled:opacity-45"
                    style={{ backgroundColor: '#2b2834', color: '#aed2ff', border: '1px solid rgba(174,210,255,0.3)' }}
                  >
                    Preview (0 credits)
                  </button>
                </div>
              ) : (
                elVoicesMsg && (
                  <p className="text-[11px]" style={{ color: '#ffb4ab' }}>
                    {elVoicesMsg}
                  </p>
                )
              )}
            </div>
          </div>

          {providers.map((p) => {
            const st = statusMap[p.id];
            const isBusy = busyId === p.id;
            return (
              <div
                key={p.id}
                className="rounded-xl p-3.5 space-y-2.5"
                style={{
                  backgroundColor: '#1c1a25',
                  border: p.is_active
                    ? '1px solid rgba(255, 198, 100, 0.65)'
                    : '1px solid rgba(174, 210, 255, 0.18)',
                }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {p.id === 'ollama' ? (
                      <Cpu className="w-4 h-4" style={{ color: '#aed2ff' }} />
                    ) : (
                      <Cloud className="w-4 h-4" style={{ color: '#ffc664' }} />
                    )}
                    <span className="text-sm font-bold">{p.label}</span>
                    <span
                      className="hud-font-mono text-[10px] px-2 py-0.5 rounded-full uppercase"
                      style={{
                        backgroundColor: 'rgba(174,210,255,0.12)',
                        color: '#aed2ff',
                      }}
                    >
                      {p.kind}
                    </span>
                    {p.is_active && (
                      <span
                        className="hud-font-mono text-[10px] px-2 py-0.5 rounded-full uppercase"
                        style={{
                          backgroundColor: 'rgba(255,198,100,0.2)',
                          color: '#ffc664',
                        }}
                      >
                        Active
                      </span>
                    )}
                  </div>
                  <span className="hud-font-mono text-[11px]" style={{ color: '#d4c4af' }}>
                    {!p.requires_key
                      ? 'Local (no key needed)'
                      : p.configured
                        ? `Saved: ${p.masked_key}${p.encrypted ? ' (DPAPI)' : ''}`
                        : 'No key'}
                  </span>
                </div>

                {p.free_tier_note && (
                  <p className="text-[11px]" style={{ color: '#9d8f7c' }}>
                    {p.free_tier_note}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  {p.requires_key && (
                    <input
                      type="password"
                      value={keyDrafts[p.id] || ''}
                      onChange={(e) => setKeyDrafts((d) => ({ ...d, [p.id]: e.target.value }))}
                      placeholder={p.configured ? 'Enter new key to replace…' : 'Paste API key…'}
                      aria-label={`${p.label} API key`}
                      className="flex-1 min-w-[180px] rounded-lg px-3 py-1.5 text-xs outline-none"
                      style={{
                        backgroundColor: '#201e2a',
                        border: '1px solid rgba(174,210,255,0.25)',
                        color: '#e6e0f0',
                      }}
                    />
                  )}

                  <select
                    value={modelDrafts[p.id] || p.selected_model}
                    onChange={(e) => setModelDrafts((d) => ({ ...d, [p.id]: e.target.value }))}
                    aria-label={`${p.label} model`}
                    className="rounded-lg px-2.5 py-1.5 text-xs outline-none"
                    style={{
                      backgroundColor: '#201e2a',
                      border: '1px solid rgba(174,210,255,0.25)',
                      color: '#e6e0f0',
                    }}
                  >
                    {p.models.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleSave(p)}
                    className="px-3 py-1.5 rounded-full text-xs font-bold cursor-pointer disabled:opacity-45"
                    style={{ backgroundColor: '#2b2834', color: '#e6e0f0', border: '1px solid rgba(174,210,255,0.3)' }}
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    disabled={isBusy || (p.requires_key && !p.configured)}
                    onClick={() => void handleTest(p)}
                    className="px-3 py-1.5 rounded-full text-xs font-bold cursor-pointer disabled:opacity-45"
                    style={{ backgroundColor: '#2b2834', color: '#aed2ff', border: '1px solid rgba(174,210,255,0.3)' }}
                  >
                    Test
                  </button>
                  {p.kind === 'llm' && (
                    <button
                      type="button"
                      disabled={isBusy || p.is_active || (p.requires_key && !p.configured)}
                      onClick={() => void handleUse(p)}
                      className="px-3 py-1.5 rounded-full text-xs font-bold cursor-pointer disabled:opacity-45"
                      style={{ backgroundColor: '#ffc664', color: '#281900' }}
                    >
                      Use this
                    </button>
                  )}
                  {p.requires_key && p.configured && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleRemove(p)}
                      aria-label={`Remove ${p.label} key`}
                      title="Remove key"
                      className="p-1.5 rounded-full cursor-pointer disabled:opacity-45"
                      style={{ color: '#ffb4ab', border: '1px solid rgba(255,180,171,0.35)' }}
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                {st && (
                  <div
                    className="flex items-center gap-1.5 text-[11px]"
                    style={{ color: st.ok ? '#6ee7b7' : '#ffb4ab' }}
                  >
                    {st.ok ? <CheckCircle2 className="w-3.5 h-3.5" /> : <AlertCircle className="w-3.5 h-3.5" />}
                    <span>{st.msg}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
