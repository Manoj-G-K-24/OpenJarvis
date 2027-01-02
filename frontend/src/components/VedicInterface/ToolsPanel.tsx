import React, { useCallback, useEffect, useState } from 'react';
import {
  X,
  ShieldAlert,
  CloudSun,
  Newspaper,
  FolderLock,
  BookOpen,
  Trash2,
  Plus,
  ExternalLink,
} from 'lucide-react';

interface ApprovalItem {
  id: string;
  action: string;
  summary: string;
  status: string;
}

interface ToolsPanelProps {
  onClose: () => void;
}

export const ToolsPanel: React.FC<ToolsPanelProps> = ({ onClose }) => {
  const [tab, setTab] = useState<'approvals' | 'info' | 'folders' | 'study'>('approvals');
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const [folderDraft, setFolderDraft] = useState('');
  const [city, setCity] = useState('Bengaluru');
  const [weatherInfo, setWeatherInfo] = useState<{
    source?: string;
    city?: string;
    temperature_c?: number;
    humidity_pct?: number;
    wind_kmh?: number;
    message?: string;
  } | null>(null);
  const [newsFeed, setNewsFeed] = useState('the_hindu');
  const [newsData, setNewsData] = useState<{
    source?: string;
    items?: Array<{ title: string; link: string }>;
    message?: string;
  } | null>(null);
  const [studyText, setStudyText] = useState('');
  const [studyMode, setStudyMode] = useState<'explain' | 'quiz' | 'translate_kn'>('translate_kn');
  const [approveCloud, setApproveCloud] = useState(false);
  const [studyResult, setStudyResult] = useState<{ source?: string; reply?: string; error?: string } | null>(null);
  const [urlDraft, setUrlDraft] = useState('');
  const [statusMsg, setStatusMsg] = useState('');

  const loadApprovals = useCallback(async () => {
    const res = await fetch('/v1/tools/approvals').catch(() => null);
    if (res && res.ok) {
      const data = await res.json();
      setApprovals(data.items || []);
    }
  }, []);

  const loadFolders = useCallback(async () => {
    const res = await fetch('/v1/tools/folders').catch(() => null);
    if (res && res.ok) {
      const data = await res.json();
      setFolders(data.allowed_folders || []);
    }
  }, []);

  useEffect(() => {
    void loadApprovals();
    void loadFolders();
    const id = window.setInterval(() => void loadApprovals(), 4000);
    return () => window.clearInterval(id);
  }, [loadApprovals, loadFolders]);

  const handleDecision = async (id: string, approve: boolean) => {
    const endpoint = `/v1/tools/approvals/${id}/${approve ? 'approve' : 'deny'}`;
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: { 'X-Krishna-UI-Approval': 'user-click' },
    });
    const data = await res.json().catch(() => ({}));
    setStatusMsg(data.message || data.detail || '');
    await loadApprovals();
  };

  const fetchWeather = async () => {
    const res = await fetch(`/v1/tools/weather?city=${encodeURIComponent(city)}`);
    setWeatherInfo(await res.json());
  };

  const fetchNews = async (feedKey = newsFeed) => {
    const res = await fetch(`/v1/tools/news?feed=${encodeURIComponent(feedKey)}&limit=6`);
    setNewsData(await res.json());
  };

  const addFolder = async () => {
    if (!folderDraft.trim()) return;
    const res = await fetch('/v1/tools/folders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder: folderDraft.trim() }),
    });
    const data = await res.json();
    if (data.ok) {
      setFolders(data.allowed_folders || []);
      setFolderDraft('');
      setStatusMsg('Folder added.');
    } else {
      setStatusMsg(data.message || 'Could not add folder.');
    }
  };

  const removeFolder = async (folder: string) => {
    const res = await fetch(`/v1/tools/folders?folder=${encodeURIComponent(folder)}`, {
      method: 'DELETE',
    });
    const data = await res.json();
    if (data.ok) setFolders(data.allowed_folders || []);
  };

  const openUrl = async () => {
    if (!urlDraft.trim()) return;
    const res = await fetch('/v1/tools/browser/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: urlDraft.trim() }),
    });
    const data = await res.json();
    setStatusMsg(data.message || '');
  };

  const runStudy = async () => {
    setStudyResult(null);
    const res = await fetch('/v1/tools/study', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text: studyText,
        mode: studyMode,
        user_approved_cloud: approveCloud,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setStudyResult({ error: data.detail || 'Blocked' });
      return;
    }
    setStudyResult({ source: data.source, reply: data.reply });
  };

  const pendingCount = approvals.filter((a) => a.status === 'pending').length;

  return (
    <aside
      aria-label="Tools, sources and approvals"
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
          Tools &amp; Approvals
        </span>
        <button type="button" onClick={onClose} aria-label="Close tools panel" className="p-1 cursor-pointer">
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="grid grid-cols-4 gap-1 p-2 shrink-0" style={{ borderBottom: '1px solid rgba(174,210,255,0.14)' }}>
        {([
          ['approvals', `Approve (${pendingCount})`, ShieldAlert],
          ['info', 'Info', CloudSun],
          ['folders', 'Folders', FolderLock],
          ['study', 'Study', BookOpen],
        ] as const).map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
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

      {statusMsg && (
        <div className="px-3 py-1.5 text-[11px]" style={{ color: '#6ee7b7', backgroundColor: 'rgba(16,185,129,0.1)' }}>
          {statusMsg}
        </div>
      )}

      <div className="hud-scroll flex-1 overflow-y-auto p-3 space-y-3 text-xs">
        {tab === 'approvals' && (
          <div className="space-y-2">
            <p className="text-[11px]" style={{ color: '#d4c4af' }}>
              No answer means <strong>NO</strong>. Only clicking a button here can approve deleting, overwriting, or submitting forms.
            </p>
            {approvals.length === 0 ? (
              <p style={{ color: '#9d8f7c' }}>No approval requests queued.</p>
            ) : (
              approvals.map((a) => (
                <div key={a.id} className="p-2.5 rounded-xl space-y-2" style={{ backgroundColor: '#1c1a25', border: '1px solid rgba(255,198,100,0.3)' }}>
                  <div className="font-bold text-[#ffc664]">{a.action}</div>
                  <div className="break-words">{a.summary}</div>
                  {a.status === 'pending' ? (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => void handleDecision(a.id, true)}
                        className="flex-1 py-1 rounded-full font-bold cursor-pointer"
                        style={{ backgroundColor: '#6ee7b7', color: '#052e16' }}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDecision(a.id, false)}
                        className="flex-1 py-1 rounded-full font-bold cursor-pointer"
                        style={{ backgroundColor: '#93000a', color: '#ffb4ab' }}
                      >
                        Deny
                      </button>
                    </div>
                  ) : (
                    <div className="hud-font-mono text-[10px]" style={{ color: '#aed2ff' }}>
                      Status: {a.status.toUpperCase()}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'info' && (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <div className="flex gap-1.5">
                <input
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="City..."
                  className="flex-1 rounded-lg px-2 py-1 outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
                />
                <button type="button" onClick={() => void fetchWeather()} className="px-3 py-1 rounded-full font-bold cursor-pointer" style={{ backgroundColor: '#ffc664', color: '#281900' }}>
                  Weather
                </button>
              </div>
              {weatherInfo && (
                <div className="p-2 rounded-lg" style={{ backgroundColor: '#1c1a25' }}>
                  {weatherInfo.temperature_c !== undefined ? (
                    <>
                      <div>{weatherInfo.city}: <strong>{weatherInfo.temperature_c}°C</strong> · Humidity {weatherInfo.humidity_pct}% · Wind {weatherInfo.wind_kmh} km/h</div>
                      <div className="hud-font-mono text-[10px] mt-1" style={{ color: '#aed2ff' }}>Source: {weatherInfo.source}</div>
                    </>
                  ) : (
                    <div>{weatherInfo.message}</div>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-1.5 pt-2" style={{ borderTop: '1px solid rgba(174,210,255,0.14)' }}>
              <div className="flex gap-1.5">
                <select
                  value={newsFeed}
                  onChange={(e) => {
                    setNewsFeed(e.target.value);
                    void fetchNews(e.target.value);
                  }}
                  className="flex-1 rounded-lg px-2 py-1 outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
                >
                  <option value="the_hindu">The Hindu (National)</option>
                  <option value="bbc_world">BBC News (World)</option>
                  <option value="google_news_in">Google News (India)</option>
                </select>
                <button type="button" onClick={() => void fetchNews()} className="px-3 py-1 rounded-full font-bold cursor-pointer flex items-center gap-1" style={{ backgroundColor: '#ffc664', color: '#281900' }}>
                  <Newspaper className="w-3 h-3" /> News
                </button>
              </div>
              {newsData && (
                <div className="p-2 rounded-lg space-y-1.5" style={{ backgroundColor: '#1c1a25' }}>
                  <div className="hud-font-mono text-[10px]" style={{ color: '#aed2ff' }}>
                    Source: {newsData.source} · untrusted data
                  </div>
                  {(newsData.items || []).map((it, i) => (
                    <a key={i} href={it.link} target="_blank" rel="noreferrer" className="block hover:underline text-[11px]">
                      • {it.title}
                    </a>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-1.5 pt-2" style={{ borderTop: '1px solid rgba(174,210,255,0.14)' }}>
              <div className="flex gap-1.5">
                <input
                  value={urlDraft}
                  onChange={(e) => setUrlDraft(e.target.value)}
                  placeholder="https://..."
                  className="flex-1 rounded-lg px-2 py-1 outline-none"
                  style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
                />
                <button type="button" onClick={() => void openUrl()} className="px-3 py-1 rounded-full font-bold cursor-pointer flex items-center gap-1" style={{ backgroundColor: '#2b2834', color: '#aed2ff', border: '1px solid rgba(174,210,255,0.3)' }}>
                  <ExternalLink className="w-3 h-3" /> Open
                </button>
              </div>
            </div>
          </div>
        )}

        {tab === 'folders' && (
          <div className="space-y-2">
            <p className="text-[11px]" style={{ color: '#d4c4af' }}>
              Krishna can read/delete/overwrite files <strong>only</strong> inside folders you list here.
            </p>
            <div className="flex gap-1.5">
              <input
                value={folderDraft}
                onChange={(e) => setFolderDraft(e.target.value)}
                placeholder="e.g. D:\Notes"
                className="flex-1 rounded-lg px-2 py-1.5 outline-none"
                style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
              />
              <button type="button" onClick={() => void addFolder()} className="px-2.5 py-1.5 rounded-lg cursor-pointer" style={{ backgroundColor: '#ffc664', color: '#281900' }}>
                <Plus className="w-3.5 h-3.5" />
              </button>
            </div>
            {folders.length === 0 ? (
              <p style={{ color: '#9d8f7c' }}>No folders allowed yet (all file access blocked).</p>
            ) : (
              folders.map((f) => (
                <div key={f} className="flex items-center justify-between gap-2 p-2 rounded-lg" style={{ backgroundColor: '#1c1a25' }}>
                  <span className="truncate">{f}</span>
                  <button type="button" onClick={() => void removeFolder(f)} className="cursor-pointer" style={{ color: '#ffb4ab' }}>
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'study' && (
          <div className="space-y-2">
            <textarea
              value={studyText}
              onChange={(e) => setStudyText(e.target.value)}
              rows={4}
              placeholder="Paste notes or study text here..."
              className="w-full rounded-lg p-2 outline-none"
              style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
            />
            <select
              value={studyMode}
              onChange={(e) => setStudyMode(e.target.value as 'explain' | 'quiz' | 'translate_kn')}
              className="w-full rounded-lg px-2 py-1.5 outline-none"
              style={{ backgroundColor: '#201e2a', border: '1px solid rgba(174,210,255,0.25)' }}
            >
              <option value="translate_kn">Translate &amp; Explain in Kannada</option>
              <option value="explain">Explain Simply (English)</option>
              <option value="quiz">Create 3 Quiz Questions</option>
            </select>
            <label className="flex items-center gap-2 text-[11px]" style={{ color: '#d4c4af' }}>
              <input type="checkbox" checked={approveCloud} onChange={(e) => setApproveCloud(e.target.checked)} />
              <span>I approve sending this text to Gemini</span>
            </label>
            <button
              type="button"
              onClick={() => void runStudy()}
              className="w-full py-1.5 rounded-full font-bold cursor-pointer"
              style={{ backgroundColor: '#ffc664', color: '#281900' }}
            >
              Run Study Helper
            </button>
            {studyResult?.error && (
              <div className="text-[11px]" style={{ color: '#ffb4ab' }}>{studyResult.error}</div>
            )}
            {studyResult?.reply && (
              <div className="p-2 rounded-lg whitespace-pre-wrap" style={{ backgroundColor: '#1c1a25' }}>
                <div className="hud-font-mono text-[10px] mb-1" style={{ color: '#aed2ff' }}>Source: {studyResult.source}</div>
                {studyResult.reply}
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
