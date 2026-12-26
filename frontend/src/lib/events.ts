// Usage events: which pages and features are used. Kind and a short fixed detail only, never search
// text. Fire and forget: a failure (or no sign-in yet) is silently dropped and never slows a page.
// The server checks every kind and detail and keeps a visit to once per half hour.

export type EventKind = 'visit' | 'search' | 'request_open' | 'deck_view' | 'log_view' | 'install_view' | 'play_tap';

export function track(kind: EventKind, detail = ''): void {
  try {
    void fetch('/api/me/events', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, detail }),
      keepalive: true,
    }).catch(() => {});
  } catch {
    // Never let reporting break the page.
  }
}

/** The device family, for the install screen. */
export function installDevice(ua: string, touchPoints: number): 'ios' | 'android' | 'other' {
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touchPoints > 1)) return 'ios';
  if (/Android/.test(ua)) return 'android';
  return 'other';
}
