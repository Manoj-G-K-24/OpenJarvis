import React, { useCallback, useEffect, useState } from 'react';
import { X, Mail, Calendar, Send, RefreshCw, ShieldCheck } from 'lucide-react';

interface GoogleStatus {
  client_secret_present: boolean;
  client_secret_path: string;
  connected: boolean;
  reconnect_required: boolean;
}

interface TelegramStatus {
  configured: boolean;
  masked_token: string;
  locked_chat_id: string;
}

interface ConnectionsPanelProps {
  onClose: () => void;
}

export const ConnectionsPanel: React.FC<ConnectionsPanelProps> = ({ onClose }) => {
  const [google, setGoogle] = useState<GoogleStatus | null>(null);
  const [telegram, setTelegram] = useState<TelegramStatus | null>(null);
  const [events, setEvents] = useState<Array<{ summary: string; start: string }>>([]);
  const [emails, setEmails] = useState<Array<{ id: string; from: string; subject: string; snippet: string }>>([]);
  const [tokenDraft, setTokenDraft] = useState('');
  const [detectedChats, setDetectedChats] = useState<Array<{ chat_id: string; name: string; text: string }>>([]);
  const [draftTo, setDraftTo] = useState('');
  const [draftSubject, setDraftSubject] = useState('');
  const [draftBody, setDraftBody] = useState('');
  const [notice, setNotice] = useState('');

  const loadStatus = useCallback(async () => {
    const res = await fetch('/v1/connections/status').catch(() => null);
    if (res && res.ok) {
      const data = await res.json();
      setGoogle(data.google);
      setTelegram(data.telegram);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const connectGoogle = async () => {
    const res = await fetch('/v1/connections/google/auth-url');
    const data = await res.json();
    if (data.ok && data.auth_url) {
      window.open(data.auth_url, '_blank', 'noopener,noreferrer');
      setNotice('Complete Google sign-in in the new tab, then click Refresh.');
    } else {
      setNotice(data.message || 'Missing Google client secret JSON.');
    }
  };

  const loadCalendar = async () => {
    const res = await fetch('/v1/connections/google/calendar');
    const data = await res.json();
    if (data.reconnect_required) {
      setNotice(data.message || 'Google sign-in expired. Click Reconnect Google.');
      await loadStatus();
      return;
    }
    setEvents(data.events || []);
    if (!data.ok) setNotice(data.message || 'Could not load calendar.');
  };

  const loadGmail = async () => {
    const res = await fetch('/v1/connections/google/gmail');
    const data = await res.json();
    if (data.reconnect_required) {
      setNotice(data.message || 'Google sign-in expired. Click Reconnect Google.');
      await loadStatus();
      return;
    }
    setEmails(data.messages || []);
    if (!data.ok) setNotice(data.message || 'Could not load Gmail.');
  };

  const saveDraft = async () => {
    if (!draftTo.trim() || !draftSubject.trim()) return;
    const res = await fetch('/v1/connections/google/gmail/draft', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ to: draftTo, subject: draftSubject, body: draftBody }),
    });
    const data = await res.json();
    setNotice(data.message || '');
    if (data.ok) {
      setDraftTo('');
      setDraftSubject('');
      setDraftBody('');
    }
  };

  const saveTelegramToken = async () => {
    if (!tokenDraft.trim()) return;
    const res = await fetch('/v1/connections/telegram/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: tokenDraft.trim() }),
    });
    if (res.ok) {
      setTokenDraft('');
      setNotice('Telegram token saved (encrypted locally). Now message your bot and click Detect chat_id.');
      await loadStatus();
    }
  };

  const detectChatId = async () => {
    const res = await fetch('/v1/connections/telegram/detect', { method: 'POST' });
    const data = await res.json();
    if (data.ok) {
      setDetectedChats(data.candidates || []);
      setNotice('Click Confirm & Lock on your chat ID.');
    } else {
      setNotice(data.message || 'No messages detected yet.');
    }
  };

  const confirmChatId = async (chatId: string) => {
    const res = await fetch('/v1/connections/telegram/confirm-chat-id', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: chatId }),
    });
    if (res.ok) {
      setDetectedChats([]);
      setNotice(`Locked Telegram bot to chat_id ${chatId}.`);
      await loadStatus();
    }
  };

  return (
    <aside
      aria-label="Connections panel"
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
        <span className="hud-font-display text-lg font-semibold" style={{ color: '#ffc664' }}>
          Connections
        </span>
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={() => void loadStatus()} title="Refresh" className="p-1 cursor-pointer">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          <button type="button" onClick={onClose} aria-label="Close connections panel" className="p-1 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {notice && (
        <div className="px-3 py-1.5 text-[11px]" style={{ color: '#ffc664', backgroundColor: 'rgba(255,198,100,0.1)' }}>
          {notice}
        </div>
      )}

      <div className="hud-scroll flex-1 overflow-y-auto p-3 space-y-4 text-xs">
        {/* Google Section */}
        <section className="space-y-2 p-3 rounded-xl" style={{ backgroundColor: '#1c1a25', border: '1px solid rgba(174,210,255,0.2)' }}>
          <div className="flex items-center justify-between">
            <span className="font-bold text-[#aed2ff]">Google Calendar &amp; Gmail</span>
            <span className="hud-font-mono text-[10px]" style={{ color: google?.connected ? '#6ee7b7' : '#ffb4ab' }}>
              {google?.reconnect_required ? 'EXPIRED' : google?.connected ? 'CONNECTED' : 'NOT CONNECTED'}
            </span>
          </div>
          <p className="text-[11px]" style={{ color: '#d4c4af' }}>
            Read-only Calendar · Gmail read + <strong>draft only</strong> (sending is hard-blocked in code).
          </p>
          <button
            type="button"
            onClick={() => void connectGoogle()}
            className="w-full py-1.5 rounded-full font-bold cursor-pointer"
            style={{ backgroundColor: '#ffc664', color: '#281900' }}
          >
            {google?.reconnect_required ? 'Reconnect Google' : google?.connected ? 'Reconnect Google' : 'Connect Google'}
          </button>

          {google?.connected && (
            <div className="space-y-2 pt-2">
              <div className="flex gap-2">
                <button type="button" onClick={() => void loadCalendar()} className="flex-1 py-1 rounded-full cursor-pointer flex items-center justify-center gap-1" style={{ backgroundColor: '#2b2834', color: '#aed2ff' }}>
                  <Calendar className="w-3 h-3" /> Events
                </button>
                <button type="button" onClick={() => void loadGmail()} className="flex-1 py-1 rounded-full cursor-pointer flex items-center justify-center gap-1" style={{ backgroundColor: '#2b2834', color: '#aed2ff' }}>
                  <Mail className="w-3 h-3" /> Inbox
                </button>
              </div>
              {events.length > 0 && (
                <div className="space-y-1 text-[11px]">
                  <div className="hud-font-mono text-[10px]" style={{ color: '#aed2ff' }}>Source: Google Calendar (untrusted)</div>
                  {events.map((e, i) => <div key={i}>• {e.summary} ({e.start})</div>)}
                </div>
              )}
              {emails.length > 0 && (
                <div className="space-y-1 text-[11px]">
                  <div className="hud-font-mono text-[10px]" style={{ color: '#aed2ff' }}>Source: Gmail (untrusted)</div>
                  {emails.map((m) => <div key={m.id}>• <strong>{m.subject}</strong> — {m.from}</div>)}
                </div>
              )}
              <div className="space-y-1.5 pt-2" style={{ borderTop: '1px solid rgba(174,210,255,0.14)' }}>
                <div className="text-[11px] font-bold">Save Draft Only (Never Sends)</div>
                <input value={draftTo} onChange={(e) => setDraftTo(e.target.value)} placeholder="To..." className="w-full rounded px-2 py-1 outline-none" style={{ backgroundColor: '#201e2a' }} />
                <input value={draftSubject} onChange={(e) => setDraftSubject(e.target.value)} placeholder="Subject..." className="w-full rounded px-2 py-1 outline-none" style={{ backgroundColor: '#201e2a' }} />
                <textarea value={draftBody} onChange={(e) => setDraftBody(e.target.value)} rows={2} placeholder="Body..." className="w-full rounded px-2 py-1 outline-none" style={{ backgroundColor: '#201e2a' }} />
                <button type="button" onClick={() => void saveDraft()} className="w-full py-1 rounded-full font-bold cursor-pointer" style={{ backgroundColor: '#2b2834', color: '#6ee7b7' }}>
                  Save Draft in Gmail
                </button>
              </div>
            </div>
          )}
        </section>

        {/* Telegram Section */}
        <section className="space-y-2 p-3 rounded-xl" style={{ backgroundColor: '#1c1a25', border: '1px solid rgba(174,210,255,0.2)' }}>
          <div className="flex items-center justify-between">
            <span className="font-bold text-[#aed2ff] flex items-center gap-1"><Send className="w-3 h-3" /> Telegram Bot</span>
            <span className="hud-font-mono text-[10px]" style={{ color: telegram?.locked_chat_id ? '#6ee7b7' : '#d4c4af' }}>
              {telegram?.locked_chat_id ? `LOCKED: ${telegram.locked_chat_id}` : 'UNLOCKED'}
            </span>
          </div>
          <p className="text-[11px]" style={{ color: '#d4c4af' }}>
            Encrypted locally (DPAPI). Never shares emails, files, or clipboard. Never approves actions.
          </p>
          <div className="flex gap-1.5">
            <input
              type="password"
              value={tokenDraft}
              onChange={(e) => setTokenDraft(e.target.value)}
              placeholder={telegram?.configured ? `Saved: ${telegram.masked_token}` : 'Paste @BotFather token...'}
              className="flex-1 rounded-lg px-2 py-1.5 outline-none"
              style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
            />
            <button type="button" onClick={() => void saveTelegramToken()} className="px-3 py-1.5 rounded-full font-bold cursor-pointer" style={{ backgroundColor: '#ffc664', color: '#281900' }}>
              Save
            </button>
          </div>
          <button
            type="button"
            disabled={!telegram?.configured}
            onClick={() => void detectChatId()}
            className="w-full py-1.5 rounded-full font-bold cursor-pointer disabled:opacity-45"
            style={{ backgroundColor: '#2b2834', color: '#aed2ff', border: '1px solid rgba(174,210,255,0.3)' }}
          >
            Detect my chat_id
          </button>
          {detectedChats.map((c) => (
            <div key={c.chat_id} className="flex items-center justify-between gap-2 p-2 rounded-lg" style={{ backgroundColor: '#201e2a' }}>
              <div>
                <div className="font-bold">{c.name} ({c.chat_id})</div>
                <div className="text-[10px]" style={{ color: '#9d8f7c' }}>"{c.text}"</div>
              </div>
              <button
                type="button"
                onClick={() => void confirmChatId(c.chat_id)}
                className="px-2.5 py-1 rounded-full text-[10px] font-bold cursor-pointer flex items-center gap-1"
                style={{ backgroundColor: '#6ee7b7', color: '#052e16' }}
              >
                <ShieldCheck className="w-3 h-3" /> Lock
              </button>
            </div>
          ))}
        </section>
      </div>
    </aside>
  );
};
