// Words for every state the app shows: a small nautical tagline over a plain caption.
// The caption is the main text and must make sense alone (screen readers, notifications, toasts).
// See docs/design.md section 2.
import type { Announcement, HitState, RequestStatus, Ticket, TicketIssue, TicketStatus } from './api';

export interface StateWords {
  /** CSS class for the tagline colour (see .tagline.* in app.css). */
  tone: string;
  tagline: string;
  caption: string;
}

export function requestWords(r: Pick<RequestStatus, 'state' | 'progress'>): StateWords {
  switch (r.state) {
    case 'queued':
      return { tone: 'charted', tagline: 'Charted', caption: 'Looking for a copy' };
    case 'downloading':
      return {
        tone: 'sailing',
        tagline: 'Sailing',
        caption: r.progress !== null ? `Downloading · ${r.progress}%` : 'Downloading',
      };
    case 'waiting':
      return { tone: 'sailing', tagline: 'Docking', caption: 'Downloaded, waiting for Jellyfin' };
    case 'ready':
      return { tone: 'boarded', tagline: 'Boarded', caption: 'Ready to watch in Jellyfin' };
    case 'failed':
      return {
        tone: 'capsized',
        tagline: 'Capsized',
        caption: "Couldn't find a good copy. We'll keep trying, or send up a Flare",
      };
  }
}

/** Search results: titles already on the server, or already requested. */
export function hitWords(state: HitState): StateWords | null {
  if (state === 'play') return { tone: 'aboard', tagline: 'Already Aboard', caption: 'On the server' };
  if (state === 'added') return { tone: 'charted', tagline: 'Charted', caption: 'Requested, on its way' };
  return null;
}

/** What can be wrong with a title, in the order the Flare form lists them. */
export const ISSUES: { value: TicketIssue; label: string }[] = [
  { value: 'missing_subtitles', label: 'Missing subtitles' },
  { value: 'dubbed_edition', label: 'Want a dubbed edition' },
  { value: 'wont_play', label: "Won't play" },
  { value: 'other', label: 'Something else' },
];
/** Every problem a flare names, in plain words. */
export const issueWords = (t: Pick<Ticket, 'issues'>) =>
  t.issues.map((v) => ISSUES.find((i) => i.value === v)?.label ?? v).join(' · ');

export const BURNING: TicketStatus[] = ['open', 'working', 'needs_owner'];
export const isBurning = (t: Pick<Ticket, 'status'>) => BURNING.includes(t.status);

export function ticketWords(status: TicketStatus): StateWords {
  switch (status) {
    case 'open':
      return { tone: 'burning', tagline: 'Burning', caption: 'Waiting for a look' };
    case 'working':
      return { tone: 'burning', tagline: 'Burning', caption: 'Someone is working on it' };
    case 'needs_owner':
      return { tone: 'burning', tagline: 'Burning', caption: 'Passed to the admins' };
    case 'fixed':
      return { tone: 'rescued', tagline: 'Rescued', caption: 'Fixed' };
    case 'closed':
      return { tone: 'lost', tagline: 'Lost at sea', caption: 'Could not be fixed' };
  }
}

export function logWords(a: Pick<Announcement, 'kind' | 'personal'>): Omit<StateWords, 'caption'> {
  if (a.kind === 'rescued') return { tone: 'rescued', tagline: 'Rescued' };
  if (a.kind === 'lost') return { tone: 'lost', tagline: 'Lost at sea' };
  if (a.personal) return { tone: 'stowaway', tagline: 'For you' };
  return { tone: 'aboard', tagline: 'All hands' };
}
