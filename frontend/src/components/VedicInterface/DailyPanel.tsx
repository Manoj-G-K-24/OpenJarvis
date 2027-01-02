import React, { useCallback, useEffect, useState } from 'react';
import { Trash2, X, Plus, Bell, StickyNote, Brain, UserRound } from 'lucide-react';

interface MemoryItem {
  id: number;
  content: string;
  created_at: string;
}

interface NoteItem {
  id: number;
  title: string;
  content: string;
  created_at: string;
}

interface ReminderItem {
  id: number;
  content: string;
  due_iso: string;
  status: 'pending' | 'fired' | 'missed' | 'done';
}

interface ProfileState {
  user_name: string;
  tone: 'warm_friend' | 'concise' | 'formal';
  answer_length: 'short' | 'medium' | 'detailed';
}

interface DailyPanelProps {
  language: 'en' | 'kn';
  onClose: () => void;
}

export const DailyPanel: React.FC<DailyPanelProps> = ({ language, onClose }) => {
  const [tab, setTab] = useState<'memories' | 'notes' | 'reminders' | 'profile'>('reminders');
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [notes, setNotes] = useState<NoteItem[]>([]);
  const [reminders, setReminders] = useState<ReminderItem[]>([]);
  const [profile, setProfile] = useState<ProfileState>({
    user_name: '',
    tone: 'warm_friend',
    answer_length: 'short',
  });
  const [brief, setBrief] = useState('');
  const [draft, setDraft] = useState('');
  const [minutesDraft, setMinutesDraft] = useState('5');
  const [notice, setNotice] = useState('');

  const loadAll = useCallback(async () => {
    const [m, n, r, p, b] = await Promise.all([
      fetch('/v1/daily/memories').then((res) => (res.ok ? res.json() : { items: [] })),
      fetch('/v1/daily/notes').then((res) => (res.ok ? res.json() : { items: [] })),
      fetch('/v1/daily/reminders').then((res) => (res.ok ? res.json() : { items: [] })),
      fetch('/v1/daily/profile').then((res) => (res.ok ? res.json() : null)),
      fetch(`/v1/daily/brief?language=${language}`).then((res) => (res.ok ? res.json() : { brief: '' })),
    ]);
    setMemories(m.items || []);
    setNotes(n.items || []);
    setReminders(r.items || []);
    if (p) setProfile(p);
    setBrief(b.brief || '');
  }, [language]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleAdd = async () => {
    const text = draft.trim();
    if (!text) return;
    if (tab === 'memories') {
      await fetch('/v1/daily/memories', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: text }),
      });
    } else if (tab === 'notes') {
      await fetch('/v1/daily/notes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: text }),
      });
    } else if (tab === 'reminders') {
      const secs = Math.max(10, Math.round(Number(minutesDraft || 5) * 60));
      await fetch('/v1/daily/reminders', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: text, in_seconds: secs }),
      });
    }
    setDraft('');
    await loadAll();
  };

  const handleDelete = async (kind: 'memories' | 'notes' | 'reminders', id: number) => {
    await fetch(`/v1/daily/${kind}/${id}`, { method: 'DELETE' });
    await loadAll();
  };

  const handleSaveProfile = async () => {
    const res = await fetch('/v1/daily/profile', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(profile),
    });
    if (res.ok) {
      setNotice('Saved locally.');
      await loadAll();
    }
  };

  return (
    <aside
      aria-label="Local memory, notes and reminders"
      className="fixed left-4 top-20 bottom-20 z-30 w-96 max-w-[92vw] rounded-2xl flex flex-col overflow-hidden"
      style={{
        backgroundColor: 'rgba(15, 13, 24, 0.96)',
        border: '1px solid rgba(255, 198, 100, 0.42)',
        color: '#e6e0f0',
      }}
    >
      <div
        className="flex items-center justify-between px-4 py-2.5 shrink-0"
        style={{ borderBottom: '1px solid rgba(255, 198, 100, 0.2)' }}
      >
        <span className="hud-font-display text-lg font-semibold" style={{ color: '#ffc664' }}>
          Memory &amp; Daily (Local Only)
        </span>
        <button type="button" onClick={onClose} aria-label="Close daily panel" className="p-1 cursor-pointer">
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="px-3 pt-2.5 pb-2 text-[11px] leading-snug" style={{ color: '#d4c4af', borderBottom: '1px solid rgba(174,210,255,0.14)' }}>
        {brief || 'Stored only on this laptop. Never sent to Gemini without asking.'}
      </div>

      <div className="grid grid-cols-4 gap-1 p-2 shrink-0" style={{ borderBottom: '1px solid rgba(174,210,255,0.14)' }}>
        {([
          ['reminders', 'Reminders', Bell],
          ['notes', 'Notes', StickyNote],
          ['memories', 'Memory', Brain],
          ['profile', 'You', UserRound],
        ] as const).map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            onClick={() => {
              setTab(key);
              setNotice('');
            }}
            className="flex items-center justify-center gap-1 py-1.5 rounded-full text-[11px] font-bold cursor-pointer"
            style={{
              backgroundColor: tab === key ? '#ffc664' : '#201e2a',
              color: tab === key ? '#281900' : '#aed2ff',
            }}
          >
            <Icon className="w-3 h-3" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      <div className="hud-scroll flex-1 overflow-y-auto p-3 space-y-2 text-xs">
        {tab !== 'profile' && (
          <div className="flex gap-1.5 pb-2">
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={
                tab === 'reminders'
                  ? 'New reminder (EN or KN)…'
                  : tab === 'notes'
                    ? 'New local note…'
                    : 'Only saved when you ask…'
              }
              className="flex-1 rounded-lg px-2.5 py-1.5 text-xs outline-none"
              style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
            />
            {tab === 'reminders' && (
              <input
                type="number"
                min="0.2"
                step="0.5"
                value={minutesDraft}
                onChange={(e) => setMinutesDraft(e.target.value)}
                title="Minutes from now"
                className="w-14 rounded-lg px-1.5 py-1.5 text-xs outline-none"
                style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
              />
            )}
            <button
              type="button"
              onClick={() => void handleAdd()}
              aria-label="Add item"
              className="px-2.5 py-1.5 rounded-lg cursor-pointer"
              style={{ backgroundColor: '#ffc664', color: '#281900' }}
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {tab === 'memories' &&
          (memories.length === 0 ? (
            <p style={{ color: '#9d8f7c' }}>No saved memories yet. Say "remember that ..." or add above.</p>
          ) : (
            memories.map((m) => (
              <div key={m.id} className="flex items-start justify-between gap-2 p-2 rounded-lg" style={{ backgroundColor: '#1c1a25' }}>
                <span className="break-words">#{m.id} {m.content}</span>
                <button type="button" onClick={() => void handleDelete('memories', m.id)} className="cursor-pointer" style={{ color: '#ffb4ab' }}>
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          ))}

        {tab === 'notes' &&
          (notes.length === 0 ? (
            <p style={{ color: '#9d8f7c' }}>No notes saved yet.</p>
          ) : (
            notes.map((n) => (
              <div key={n.id} className="flex items-start justify-between gap-2 p-2 rounded-lg" style={{ backgroundColor: '#1c1a25' }}>
                <span className="break-words">#{n.id} {n.content}</span>
                <button type="button" onClick={() => void handleDelete('notes', n.id)} className="cursor-pointer" style={{ color: '#ffb4ab' }}>
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          ))}

        {tab === 'reminders' &&
          (reminders.length === 0 ? (
            <p style={{ color: '#9d8f7c' }}>No reminders yet. Overdue ones after restart show as MISSED.</p>
          ) : (
            reminders.map((r) => (
              <div key={r.id} className="flex items-start justify-between gap-2 p-2 rounded-lg" style={{ backgroundColor: '#1c1a25' }}>
                <div className="space-y-0.5">
                  <div className="break-words">#{r.id} {r.content}</div>
                  <div className="hud-font-mono text-[10px]" style={{ color: r.status === 'missed' ? '#ffb4ab' : r.status === 'fired' ? '#6ee7b7' : '#aed2ff' }}>
                    {r.status.toUpperCase()} · {r.due_iso}
                  </div>
                </div>
                <button type="button" onClick={() => void handleDelete('reminders', r.id)} className="cursor-pointer" style={{ color: '#ffb4ab' }}>
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          ))}

        {tab === 'profile' && (
          <div className="space-y-3">
            <label className="block space-y-1">
              <span style={{ color: '#d4c4af' }}>What should Krishna call you?</span>
              <input
                type="text"
                value={profile.user_name}
                onChange={(e) => setProfile((p) => ({ ...p, user_name: e.target.value }))}
                placeholder="e.g. Manoj"
                className="w-full rounded-lg px-2.5 py-1.5 text-xs outline-none"
                style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
              />
            </label>
            <label className="block space-y-1">
              <span style={{ color: '#d4c4af' }}>Tone</span>
              <select
                value={profile.tone}
                onChange={(e) => setProfile((p) => ({ ...p, tone: e.target.value as ProfileState['tone'] }))}
                className="w-full rounded-lg px-2.5 py-1.5 text-xs outline-none"
                style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
              >
                <option value="warm_friend">Warm Friend</option>
                <option value="concise">Concise</option>
                <option value="formal">Formal</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span style={{ color: '#d4c4af' }}>Answer Length</span>
              <select
                value={profile.answer_length}
                onChange={(e) => setProfile((p) => ({ ...p, answer_length: e.target.value as ProfileState['answer_length'] }))}
                className="w-full rounded-lg px-2.5 py-1.5 text-xs outline-none"
                style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)', color: '#e6e0f0' }}
              >
                <option value="short">Short (1–3 sentences)</option>
                <option value="medium">Medium</option>
                <option value="detailed">Detailed</option>
              </select>
            </label>
            <button
              type="button"
              onClick={() => void handleSaveProfile()}
              className="w-full py-2 rounded-full font-bold cursor-pointer"
              style={{ backgroundColor: '#ffc664', color: '#281900' }}
            >
              Save Persona Settings
            </button>
            {notice && <p className="text-[11px]" style={{ color: '#6ee7b7' }}>{notice}</p>}
          </div>
        )}
      </div>
    </aside>
  );
};
