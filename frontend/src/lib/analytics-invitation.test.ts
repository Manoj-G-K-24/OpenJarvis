import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ fetchIdentity: vi.fn() }));
vi.mock('./analytics', () => ({ fetchAnalyticsIdentity: mocks.fetchIdentity }));
import { offerAnalyticsChoice } from './analytics-invitation';

const seenKey = 'openjarvis-analytics-choice-seen';
let stored: Map<string, string>;

beforeEach(() => {
  vi.resetAllMocks();
  stored = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
  });
});
afterEach(() => vi.unstubAllGlobals());

const invitation = (sharingModalSeen: boolean, ready = true) => ({
  ready,
  sharingModalSeen,
  open: vi.fn(),
  markSharingModalSeen: vi.fn(),
});

describe('analytics invitation disabled by default in fork', () => {
  it('never opens the Mac mini / analytics popup on first launch', () => {
    const request = invitation(false, true);
    const cleanup = offerAnalyticsChoice(request);
    expect(cleanup).toBeUndefined();
    expect(request.open).not.toHaveBeenCalled();
    expect(request.markSharingModalSeen).toHaveBeenCalledOnce();
    expect(stored.get(seenKey)).toBe('true');
    expect(mocks.fetchIdentity).not.toHaveBeenCalled();
  });

  it('keeps popup closed even while setup is incomplete', () => {
    const request = invitation(false, false);
    offerAnalyticsChoice(request);
    expect(request.open).not.toHaveBeenCalled();
    expect(request.markSharingModalSeen).toHaveBeenCalledOnce();
    expect(stored.get(seenKey)).toBe('true');
    expect(mocks.fetchIdentity).not.toHaveBeenCalled();
  });

  it('never queries analytics identity or opens popup for existing users', () => {
    const request = invitation(true, true);
    mocks.fetchIdentity.mockResolvedValue({ choice_recorded: false });
    offerAnalyticsChoice(request);
    expect(request.open).not.toHaveBeenCalled();
    expect(mocks.fetchIdentity).not.toHaveBeenCalled();
    expect(stored.get(seenKey)).toBe('true');
  });

  it('handles localStorage errors gracefully without throwing or opening popup', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => null,
      setItem: () => { throw new Error('Storage disabled'); },
    });
    const request = invitation(false, true);
    expect(() => offerAnalyticsChoice(request)).not.toThrow();
    expect(request.open).not.toHaveBeenCalled();
  });
});
