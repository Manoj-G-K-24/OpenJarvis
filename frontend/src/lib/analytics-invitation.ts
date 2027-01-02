const ANALYTICS_SEEN_KEY = 'openjarvis-analytics-choice-seen';

interface AnalyticsInvitation {
  ready: boolean;
  sharingModalSeen: boolean;
  open: () => void;
  markSharingModalSeen: () => void;
}

/**
 * Disabled by default in this independent fork: do NOT auto-open the upstream
 * "Win a Mac mini" / PostHog analytics / Supabase leaderboard popup on first launch.
 */
export function offerAnalyticsChoice({
  markSharingModalSeen,
}: AnalyticsInvitation): (() => void) | undefined {
  markSharingModalSeen();
  try {
    localStorage.setItem(ANALYTICS_SEEN_KEY, 'true');
  } catch {
    /* ignore storage restrictions */
  }
  return undefined;
}
