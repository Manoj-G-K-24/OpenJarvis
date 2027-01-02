import React, { useCallback, useEffect, useState } from 'react';
import { X, Activity, Archive, Power, Keyboard } from 'lucide-react';

interface HealthData {
  disk_free_gb: number;
  disk_total_gb: number;
  active_brain?: { provider: string; model: string; is_cloud: boolean };
  gemini_key_saved: boolean;
  elevenlabs_key_saved: boolean;
  google?: { connected: boolean; reconnect_required: boolean };
  telegram?: { configured: boolean; locked_chat_id: string };
  autostart?: { enabled: boolean; path: string };
  mute_shortcut: string;
  backup_count: number;
}

interface FinishingPanelProps {
  onClose: () => void;
}

export const FinishingPanel: React.FC<FinishingPanelProps> = ({ onClose }) => {
  const [health, setHealth] = useState<HealthData | null>(null);
  const [backups, setBackups] = useState<Array<{ name: string; size_bytes: number }>>([]);
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    const [h, b] = await Promise.all([
      fetch('/v1/finishing/health').then((r) => (r.ok ? r.json() : null)),
      fetch('/v1/finishing/backups').then((r) => (r.ok ? r.json() : { items: [] })),
    ]);
    if (h) setHealth(h);
    setBackups(b.items || []);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleBackup = async () => {
    const res = await fetch('/v1/finishing/backup', { method: 'POST' });
    const data = await res.json();
    if (data.ok) {
      setNotice(`Saved ${data.backup_file} (keys & tokens excluded).`);
      await load();
    }
  };

  const toggleAutostart = async () => {
    const next = !(health?.autostart?.enabled ?? false);
    const res = await fetch('/v1/finishing/autostart', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: next }),
    });
    const data = await res.json();
    if (data.ok) {
      setNotice(next ? 'Start with Windows enabled.' : 'Start with Windows disabled.');
      await load();
    }
  };

  return (
    <aside
      aria-label="System health and backups"
      className="fixed left-4 top-20 bottom-20 z-30 w-96 max-w-[92vw] rounded-2xl flex flex-col overflow-hidden"
      style={{
        backgroundColor: 'rgba(15, 13, 24, 0.96)',
        border: '1px solid rgba(174, 210, 255, 0.42)',
        color: '#e6e0f0',
      }}
    >
      <div
        className="flex items-center justify-between px-4 py-2.5 shrink-0"
        style={{ borderBottom: '1px solid rgba(174, 210, 255, 0.2)' }}
      >
        <span className="hud-font-display text-lg font-semibold flex items-center gap-2" style={{ color: '#ffc664' }}>
          <Activity className="w-4 h-4" /> Health &amp; Backup
        </span>
        <button type="button" onClick={onClose} aria-label="Close health panel" className="p-1 cursor-pointer">
          <X className="w-4 h-4" />
        </button>
      </div>

      {notice && (
        <div className="px-3 py-1.5 text-[11px]" style={{ color: '#6ee7b7', backgroundColor: 'rgba(16,185,129,0.12)' }}>
          {notice}
        </div>
      )}

      <div className="hud-scroll flex-1 overflow-y-auto p-3 space-y-3 text-xs">
        {health && (
          <div className="p-3 rounded-xl space-y-1.5 hud-font-mono text-[11px]" style={{ backgroundColor: '#1c1a25' }}>
            <div>Brain: <strong style={{ color: '#ffc664' }}>{health.active_brain?.provider} ({health.active_brain?.model})</strong></div>
            <div>Disk free: <strong>{health.disk_free_gb} GB</strong> / {health.disk_total_gb} GB</div>
            <div>Gemini key: <span style={{ color: health.gemini_key_saved ? '#6ee7b7' : '#ffb4ab' }}>{health.gemini_key_saved ? 'SAVED' : 'MISSING'}</span></div>
            <div>ElevenLabs key: <span style={{ color: health.elevenlabs_key_saved ? '#6ee7b7' : '#ffb4ab' }}>{health.elevenlabs_key_saved ? 'SAVED' : 'MISSING'}</span></div>
            <div>Google: <span style={{ color: health.google?.connected ? '#6ee7b7' : '#d4c4af' }}>{health.google?.connected ? 'CONNECTED' : 'NOT CONNECTED'}</span></div>
            <div>Telegram: <span style={{ color: health.telegram?.locked_chat_id ? '#6ee7b7' : '#d4c4af' }}>{health.telegram?.locked_chat_id ? `LOCKED (${health.telegram.locked_chat_id})` : 'OFF'}</span></div>
            <div className="flex items-center gap-1 pt-1"><Keyboard className="w-3 h-3" /> Mute shortcut: <strong>{health.mute_shortcut}</strong></div>
          </div>
        )}

        <div className="p-3 rounded-xl space-y-2" style={{ backgroundColor: '#1c1a25' }}>
          <div className="flex items-center justify-between">
            <span className="font-bold flex items-center gap-1.5"><Archive className="w-3.5 h-3.5 text-[#aed2ff]" /> Safe Backup</span>
            <button type="button" onClick={() => void handleBackup()} className="px-3 py-1 rounded-full font-bold cursor-pointer" style={{ backgroundColor: '#ffc664', color: '#281900' }}>
              Create Backup
            </button>
          </div>
          <p className="text-[11px]" style={{ color: '#d4c4af' }}>
            Saves config, notes, reminders, logs &amp; image asset folders (<code>reference image</code>, <code>stitch_dual_ai_assistant_interface</code>, <code>vedic</code>). <strong>Strictly excludes</strong> API keys, tokens, and voiceprints. See <code>docs/RESTORE_GUIDE.md</code>.
          </p>
          {backups.map((b) => (
            <div key={b.name} className="hud-font-mono text-[10px]" style={{ color: '#aed2ff' }}>
              • {b.name} ({Math.max(1, Math.round(b.size_bytes / 1024))} KB)
            </div>
          ))}
        </div>

        <div className="p-3 rounded-xl space-y-2" style={{ backgroundColor: '#1c1a25' }}>
          <div className="flex items-center justify-between">
            <span className="font-bold flex items-center gap-1.5"><Power className="w-3.5 h-3.5 text-[#aed2ff]" /> Start with Windows</span>
            <button
              type="button"
              onClick={() => void toggleAutostart()}
              className="px-3 py-1 rounded-full font-bold cursor-pointer"
              style={{
                backgroundColor: health?.autostart?.enabled ? '#6ee7b7' : '#2b2834',
                color: health?.autostart?.enabled ? '#052e16' : '#aed2ff',
              }}
            >
              {health?.autostart?.enabled ? 'ON' : 'OFF'}
            </button>
          </div>
          <p className="text-[11px]" style={{ color: '#9d8f7c' }}>
            Off by default. Launchers: <code>scripts/start_krishna.bat</code> &amp; <code>scripts/start_krishna_orb.bat</code>.
          </p>
        </div>
      </div>
    </aside>
  );
};
