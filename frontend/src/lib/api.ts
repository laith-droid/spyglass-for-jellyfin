// Thin wrapper around the backend. The session lives in an http-only cookie set by /api/login.

import { NO_FILTERS, filterQuery, type Filters } from './filters.js';

export interface Me {
  name: string;
  role: string;
  jellyfin_id: string;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { credentials: 'same-origin', ...init });
  } catch {
    throw new ApiError(0, 'Cannot reach Spyglass. Check your connection and try again.');
  }
  if (!res.ok) {
    let message = `Something went wrong (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') message = body.detail;
    } catch {
      // Not JSON: keep the generic message.
    }
    throw new ApiError(res.status, message);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

/** The signed-in user, or null when there is no valid session. */
export async function getMe(): Promise<Me | null> {
  try {
    return await call<Me>('/me');
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

/** The Jellyfin address to type into a Jellyfin app. Signed in only. */
export function getServer(): Promise<{ url: string }> {
  return call<{ url: string }>('/me/server');
}

/** `tv`: also save the account on this TV for "Who's watching?". */
export function login(username: string, password: string, tv = false): Promise<Me> {
  return call<Me>('/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password, tv }),
  });
}

/** An account saved on this TV. */
export interface DeviceAccount {
  user_id: number;
  name: string;
  image_url: string;
}

export function getDeviceAccounts(): Promise<DeviceAccount[]> {
  return call<DeviceAccount[]>('/device/accounts');
}

export function switchAccount(userId: number): Promise<Me> {
  return call<Me>('/device/switch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId }),
  });
}

export function removeDeviceAccount(userId: number): Promise<void> {
  return call<void>(`/device/accounts/${userId}`, { method: 'DELETE' });
}

/** Start a Jellyfin Quick Connect: show `code`, poll with `pending`. */
export function startQuickConnect(): Promise<{ pending: string; code: string }> {
  return call<{ pending: string; code: string }>('/auth/quickconnect/start', { method: 'POST' });
}

/** 410: the code expired. */
export function pollQuickConnect(pending: string): Promise<{ status: 'waiting' | 'done'; me: Me | null }> {
  return call<{ status: 'waiting' | 'done'; me: Me | null }>(`/auth/quickconnect/${encodeURIComponent(pending)}`);
}

/** Bytes on disk for the signed-in guest, split by type, requests on their way, and their budget. */
export interface Usage {
  movies: number;
  tv: number;
  /** Estimates of requests added but not on disk yet; the server counts them against the budget. */
  reserved: number;
  budget: number;
}

export function getUsage(): Promise<Usage> {
  return call<Usage>('/me/usage');
}

/** A request for a larger budget. `note` is the guest's own text: show it as plain text only. */
export interface SpaceRequest {
  id: number;
  /** How many more bytes were asked for; null = no amount given. */
  bytes: number | null;
  note: string;
  status: 'waiting' | 'granted' | 'declined';
  created_at: string;
}

/** The signed-in user's waiting request for more space, or null. */
export function getSpaceRequest(): Promise<SpaceRequest | null> {
  return call<SpaceRequest | null>('/me/space-request');
}

/** Ask an admin for more space (decimal GB, optional). 409 while one is already waiting. */
export function askForSpace(gb: number | null, note: string): Promise<SpaceRequest> {
  return call<SpaceRequest>('/me/space-request', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ gb, note }),
  });
}

/** play: already in Jellyfin; added: on its way; request: can be requested (estimate in bytes). */
export type HitState = 'play' | 'added' | 'request';

export interface SeasonHit {
  number: number;
  episodes: number;
  state: HitState;
  estimate: number | null;
  /** The episode count (and so the estimate) is a guess until Sonarr knows the show; shown as "about". */
  guessed: boolean;
  /** The show is in the main library: an admin adds the season, a guest asks for it (not their space). */
  main_library: boolean;
  /** The signed-in user asked for this main-library season and an admin has not answered yet. */
  asked: boolean;
}

export interface SearchHit {
  kind: 'movie' | 'series';
  title: string;
  year: number;
  overview: string;
  poster: string | null;
  tmdb_id: number | null;
  tvdb_id: number | null;
  state: HitState;
  play_url: string | null;
  /** Swiftfin link (iPhone/iPad), set with play_url when the server can make one. */
  app_url: string | null;
  estimate: number | null;
  seasons: SeasonHit[];
  /** On the server (a show: any season), so it can get a gold anchor. */
  anchorable: boolean;
}

/** An actor or director found by a search. `id` is their TMDB id. */
export interface PersonHit {
  id: number;
  name: string;
  photo: string | null;
  /** A few of their titles, or their field. */
  known_for: string | null;
}

export interface SearchResults {
  hits: SearchHit[];
  /** Actors and directors matching the text (empty without Seerr, or while filters are set). */
  people: PersonHit[];
  /** The half whose lookup failed or was too slow: its hits are absent, the other half's are complete. */
  missing: 'movies' | 'shows' | null;
  /** Seerr was out of reach, so a genre, rating, runtime or language filter could not be applied. */
  people_first?: boolean;
  limited: boolean;
}

export function search(q: string, signal?: AbortSignal, filters: Filters = NO_FILTERS): Promise<SearchResults> {
  const more = filterQuery(filters);
  return call<SearchResults>(`/search?q=${encodeURIComponent(q)}${more ? `&${more}` : ''}`, { signal });
}

/** Browse: a row (trending, popular movies, popular shows) or, with filters set, the matching titles. */
export function getDiscover(
  row: 'trending' | 'movies' | 'shows' | 'filtered',
  filters: Filters = NO_FILTERS,
  signal?: AbortSignal,
): Promise<SearchResults> {
  const more = filterQuery(filters);
  return call<SearchResults>(`/discover?row=${row}${more ? `&${more}` : ''}`, { signal });
}

/** One streaming service's movies and shows, newest first. */
export interface ServiceRow {
  name: string;
  hits: SearchHit[];
}

export function getServiceRows(signal?: AbortSignal): Promise<ServiceRow[]> {
  return call<ServiceRow[]>('/discover/services', { signal });
}

/** An actor's or director's titles, newest first. */
export interface PersonPage {
  person: PersonHit;
  hits: SearchHit[];
}

export function getPerson(id: number, signal?: AbortSignal): Promise<PersonPage> {
  return call<PersonPage>(`/person/${id}`, { signal });
}

/** Recently added titles from the main libraries (at most 12), as `play` hits. Empty when unavailable. */
export function getRecent(signal?: AbortSignal): Promise<SearchHit[]> {
  return call<SearchHit[]>('/recent', { signal });
}

/** "Picked for you": recommended titles on the server, as `play` hits. Empty hides the row. */
export function getPicked(signal?: AbortSignal): Promise<SearchHit[]> {
  return call<SearchHit[]>('/picked', { signal });
}

/** TV title page, "More like this": up to 12 similar titles on the server, as `play` hits ([] when none). */
export function getSimilar(kind: TitleKind, id: number, signal?: AbortSignal): Promise<SearchHit[]> {
  return call<SearchHit[]>(`/similar/${kind}/${id}`, { signal });
}

/** "On the server": titles the server's search finds for a described term, as `play` hits. */
export function getOnServer(term: string, signal?: AbortSignal): Promise<SearchHit[]> {
  return call<SearchHit[]>(`/search/server?q=${encodeURIComponent(term)}`, { signal });
}

export type TitleKind = 'movie' | 'series';

/** IMDb and TMDB out of 10; Rotten Tomatoes and Metacritic out of 100. */
export interface Rating {
  source: 'imdb' | 'tmdb' | 'rottenTomatoes' | 'metacritic';
  value: number;
}

/** The title page: a search hit plus its facts. Anything unknown is null or empty. */
export interface TitleDetails extends SearchHit {
  backdrop: string | null;
  certification: string | null;
  /** Minutes, movies only. */
  runtime: number | null;
  genres: string[];
  /** The movie's studio or the show's network. */
  studio: string | null;
  /** Shows: true while still running, false once ended. */
  running: boolean | null;
  ratings: Rating[];
  /** A YouTube link, built on the server from a checked video id. */
  trailer_url: string | null;
  /** On the server: who added it, as on the Deck; null when nobody is named. */
  added_by: string | null;
}

/** One movie (TMDB id) or show (TVDB id). 404: unknown title; 502: lookup or Jellyfin down. */
export function getTitle(kind: TitleKind, id: number, signal?: AbortSignal): Promise<TitleDetails> {
  return call<TitleDetails>(`/title/${kind}/${id}`, { signal });
}

/** A request that went through: added to the guest's quarters, `estimate` bytes reserved. */
export interface RequestResult {
  id: number;
  state: 'added';
  title: string;
  estimate: number;
}

/** Request a movie. Refusals (over budget, offline, already here) throw ApiError with the reason. */
export function requestMovie(tmdbId: number): Promise<RequestResult> {
  return call<RequestResult>('/requests/movie', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tmdb_id: tmdbId }),
  });
}

/** Request one season of a show. Refusals (over budget, offline, main library) throw ApiError with the reason. */
export function requestSeason(tvdbId: number, seasonNumber: number): Promise<RequestResult> {
  return call<RequestResult>('/requests/season', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tvdb_id: tvdbId, season_number: seasonNumber }),
  });
}

/** An ask for a missing season of a main-library show. An admin decides; it never uses anyone's space. */
export interface SeasonAsk {
  id: number;
  tvdb_id: number;
  season_number: number;
  title: string;
  estimate: number;
  status: 'waiting' | 'approved' | 'declined';
}

/** Ask for a main-library season (sends nothing to Sonarr). Asking again returns the same ask. */
export function askForSeason(tvdbId: number, seasonNumber: number, note: string): Promise<SeasonAsk> {
  return call<SeasonAsk>('/season-asks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tvdb_id: tvdbId, season_number: seasonNumber, note }),
  });
}

/** Admin: add a missing main-library season now (one monitor update, one search). */
export function addMainSeason(tvdbId: number, seasonNumber: number): Promise<SeasonAsk> {
  return call<SeasonAsk>('/admin/main-seasons', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tvdb_id: tvdbId, season_number: seasonNumber }),
  });
}

/** A waiting ask on the Bridge. Notes are guest text: show as plain text only. */
export interface AdminSeasonAsk extends SeasonAsk {
  /** Why the last approve failed; '' when it did not. */
  error: string;
  created_at: string;
  askers: { name: string; note: string }[];
}

export function getSeasonAsks(): Promise<AdminSeasonAsk[]> {
  return call<AdminSeasonAsk[]>('/admin/season-asks');
}

/** Approve adds the season to the main library; decline tells the askers, with the optional message. */
export function decideSeasonAsk(id: number, decision: 'approve' | 'decline', message = ''): Promise<AdminSeasonAsk> {
  return call<AdminSeasonAsk>(`/admin/season-asks/${id}/${decision}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(decision === 'decline' ? { message } : {}),
  });
}

/** A movie or one season the signed-in guest owns; `size` is bytes on disk now. */
export interface LockerItem {
  id: number;
  kind: 'movie' | 'season';
  title: string;
  season_number: number | null;
  size: number;
  /** The title in Jellyfin (website); null while Jellyfin does not list it yet or is unreachable. */
  play_url: string | null;
  /** Swiftfin link to the same title, null when the server cannot make one. */
  app_url: string | null;
  /** Small poster from Jellyfin; null when Jellyfin does not list the title. */
  poster_url: string | null;
  /** Full-size poster, there while the title is still on its way too. */
  poster: string | null;
  /** The movie's TMDB id, or the season's show by TVDB id: what a gold anchor goes on. */
  tmdb_id: number | null;
  tvdb_id: number | null;
}

export function getLocker(): Promise<LockerItem[]> {
  return call<LockerItem[]>('/locker');
}

/** Delete an item with its files; returns the bytes given back to the budget. */
export function removeFromLocker(id: number): Promise<{ freed: number }> {
  return call<{ freed: number }>(`/locker/${id}`, { method: 'DELETE' });
}

/** One of the guest's requests: queued → downloading (progress in percent) → ready, or failed. */
export interface RequestStatus {
  id: number;
  media_type: 'movie' | 'season';
  title: string;
  tmdb_id: number | null;
  tvdb_id: number | null;
  season_number: number | null;
  /** waiting: downloaded, but Jellyfin does not list it for this guest yet. */
  state: 'queued' | 'downloading' | 'waiting' | 'ready' | 'failed';
  progress: number | null;
  created_at: string;
  /** Bytes set aside when it was requested. */
  estimate: number;
  /** Set only for ready requests Jellyfin lists; null otherwise or while it is unreachable. */
  play_url: string | null;
  app_url: string | null;
  poster_url: string | null;
}

export function getRequests(): Promise<RequestStatus[]> {
  return call<RequestStatus[]>('/requests');
}

/** A server-wide announcement, or (`personal`) a message for the signed-in user only. Plain text. */
export interface Announcement {
  id: number;
  title: string;
  body: string;
  personal: boolean;
  /** '' = a plain notice; 'rescued' / 'lost' = the verdict on one of the user's flares. */
  kind: '' | 'rescued' | 'lost';
  /** A title page in the app that the entry opens, or null. */
  link: string | null;
  read: boolean;
  created_at: string;
}

export function getAnnouncements(): Promise<Announcement[]> {
  return call<Announcement[]>('/announcements');
}

export function getUnread(): Promise<{ unread: number }> {
  return call<{ unread: number }>('/announcements/unread');
}

/** Mark announcements up to `upToId` as read (the News page was opened); returns what is left unread. */
export function markAnnouncementsRead(upToId: number): Promise<{ unread: number }> {
  return call<{ unread: number }>('/announcements/read', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ up_to_id: upToId }),
  });
}

/** Clear one notice from this user's Log (it stays for everyone else). */
export function dismissAnnouncement(id: number): Promise<void> {
  return call<void>(`/announcements/${id}/dismiss`, { method: 'POST' });
}

// Help desk.

/** Hide an answered flare from the user's list (only fixed or closed ones). */
export function dismissTicket(id: number): Promise<void> {
  return call<void>(`/tickets/${id}/dismiss`, { method: 'POST' });
}

export type TicketIssue = 'missing_subtitles' | 'dubbed_edition' | 'wont_play' | 'other';
/** open / working / needs_owner = still burning; fixed / closed = resolved (closed: could not be fixed). */
export type TicketStatus = 'open' | 'working' | 'needs_owner' | 'fixed' | 'closed';

/** A help-desk ticket. `note` is the guest's own text: show it as plain text only. */
export interface Ticket {
  id: number;
  media_type: 'movie' | 'series' | 'season' | 'episode';
  jellyfin_item_id: string;
  title: string;
  /** The first of `issues`. */
  issue: TicketIssue;
  issues: TicketIssue[];
  note: string;
  status: TicketStatus;
  created_at: string;
  updated_at: string;
}

/** A movie or series in the library, to pick a ticket's title from. */
export interface LibraryTitle {
  id: string;
  kind: 'movie' | 'series';
  title: string;
  year: number | null;
}

export interface LibraryEpisode {
  id: string;
  season: number | null;
  episode: number | null;
  title: string;
  season_id: string | null;
}

export function searchLibrary(q: string, signal?: AbortSignal): Promise<LibraryTitle[]> {
  return call<LibraryTitle[]>(`/tickets/titles?q=${encodeURIComponent(q)}`, { signal });
}

export function getEpisodes(seriesId: string): Promise<LibraryEpisode[]> {
  return call<LibraryEpisode[]>(`/tickets/episodes?series_id=${encodeURIComponent(seriesId)}`);
}

export function getTickets(): Promise<Ticket[]> {
  return call<Ticket[]>('/tickets');
}

/** Open a ticket for a movie, show, season or episode (`itemId` is its Jellyfin id). */
export function openTicket(itemId: string, issues: TicketIssue[], note: string): Promise<Ticket> {
  return call<Ticket>('/tickets', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_id: itemId, issues, note }),
  });
}

// Admin only (403 for guests).

/** A signed-in user with budget and usage; movies/tv are null while Radarr/Sonarr cannot be reached. */
export interface AdminUser {
  id: number;
  name: string;
  role: string;
  budget: number;
  movies: number | null;
  tv: number | null;
  reserved: number;
  /** Flares not resolved yet. */
  open_flares: number;
  last_request_at: string | null;
  /** Their waiting request for more space, if any. */
  space_request: SpaceRequest | null;
  /** Their downloaded titles Jellyfin still does not list a day later. */
  not_in_jellyfin: number;
}

export function getAdminUsers(): Promise<AdminUser[]> {
  return call<AdminUser[]>('/admin/users');
}

/** A Jellyfin account that is not in the fleet yet. */
export interface JellyfinUser {
  jellyfin_id: string;
  name: string;
}

export function getJellyfinUsers(): Promise<JellyfinUser[]> {
  return call<JellyfinUser[]>('/admin/jellyfin-users');
}

/** What saving space did in Jellyfin: true = the guest libraries are on for them, false = that failed
 *  (`warning` says so; the budget is saved anyway), null = nothing was tried (budget 0). */
export interface BudgetSaved {
  guest_libraries: boolean | null;
  warning: string;
}

/** Put a Jellyfin account in the fleet with a budget in bytes; returns its fleet row. */
export function addFleetUser(jellyfinId: string, budget: number): Promise<AdminUser & BudgetSaved> {
  return call<AdminUser & BudgetSaved>('/admin/users', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ jellyfin_id: jellyfinId, budget }),
  });
}

/** Size-estimate accuracy from the newest daily calibration run. */
export interface EstimateAccuracy {
  /** Median absolute percentage error as a fraction (0.12 = 12%); null with no finished downloads. */
  error: number | null;
  /** Finished guest downloads it was measured on. */
  n: number;
  /** When the newest run happened (ISO), null before the first. */
  tuned_at: string | null;
}

export function getEstimateAccuracy(): Promise<EstimateAccuracy> {
  return call<EstimateAccuracy>('/admin/estimates');
}

/** A larger budget than before also grants a waiting space request; `message` then goes to their Log. */
export function setBudget(userId: number, budget: number, message = ''): Promise<BudgetSaved> {
  return call<BudgetSaved>(`/admin/users/${userId}/budget`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ budget, message }),
  });
}

/** Declines the user's waiting space request; the budget stays as it is. */
export function declineSpace(userId: number, message: string): Promise<SpaceRequest> {
  return call<SpaceRequest>(`/admin/users/${userId}/space-request/decline`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message }),
  });
}

/** One user's flares, newest first. */
export function getUserTickets(userId: number): Promise<Ticket[]> {
  return call<Ticket[]>(`/admin/users/${userId}/tickets`);
}

/** Resolves a flare; the verdict and message go to the owner's Log. */
export function resolveTicket(id: number, verdict: 'rescued' | 'lost', message: string): Promise<Ticket> {
  return call<Ticket>(`/admin/tickets/${id}/resolve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ verdict, message }),
  });
}

/** Posts a notice to the Log: server-wide, or only for `userId`. */
export function postAnnouncement(title: string, body: string, userId: number | null): Promise<{ id: number }> {
  return call<{ id: number }>('/announcements', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, body, user_id: userId }),
  });
}

/** A guest's suggestion for the main library. Title and note are guest text: show as plain text only. */
export interface AdminRecommendation {
  id: number;
  media_type: 'movie' | 'series';
  title: string;
  note: string;
  tmdb_id: number | null;
  tvdb_id: number | null;
  state: 'pending' | 'approved' | 'declined';
  created_at: string;
  decided_at: string | null;
  user_name: string;
}

export function getPendingRecommendations(): Promise<AdminRecommendation[]> {
  return call<AdminRecommendation[]>('/admin/recommendations');
}

/** Approve adds the title to the main library; decline only marks it. */
export function decideRecommendation(id: number, decision: 'approve' | 'decline'): Promise<AdminRecommendation> {
  return call<AdminRecommendation>(`/admin/recommendations/${id}/${decision}`, { method: 'POST' });
}

/** A movie or series some guest owns (a series once, with the owned season numbers). */
export interface GuestTitle {
  media_type: 'movie' | 'series';
  tmdb_id: number | null;
  tvdb_id: number | null;
  title: string;
  owners: string[];
  seasons: number[];
}

export interface Promoted {
  title: string;
  freed: number;
  torrents_removed: number;
  warning: string;
}

export function getGuestTitles(): Promise<GuestTitle[]> {
  return call<GuestTitle[]>('/admin/guest-titles');
}

/** Moves the files to the main library (never re-downloads) and frees the owners' budgets. */
export function promoteTitle(t: GuestTitle): Promise<Promoted> {
  return call<Promoted>('/admin/promote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(t.media_type === 'movie' ? { tmdb_id: t.tmdb_id } : { tvdb_id: t.tvdb_id }),
  });
}

/** Web Push: the server's VAPID public key, empty while notifications are not set up. */
export interface PushKey {
  enabled: boolean;
  public_key: string;
}

export function getPushKey(): Promise<PushKey> {
  return call<PushKey>('/push/key');
}

/** Stores this device's push subscription for the signed-in user. */
export function savePushSubscription(sub: PushSubscriptionJSON): Promise<void> {
  return call<void>('/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(sub),
  });
}

export function deletePushSubscription(endpoint: string): Promise<void> {
  return call<void>('/push/unsubscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ endpoint }),
  });
}

export function logout(): Promise<void> {
  return call<void>('/logout', { method: 'POST' });
}

// The Deck: what was added to the server and by whom, gold anchors, leaderboard, opt-out.
export interface DeckCard {
  kind: TitleKind;
  id: number;
  title: string;
  year: number;
  poster: string | null;
  added_at: string;
  /** Null: added outside any request ("New on the server"). */
  added_by: string | null;
  own: boolean;
  anchors: number;
  anchored: boolean;
  play_url: string | null;
  app_url: string | null;
}

export interface AnchorState {
  anchors: number;
  anchored: boolean;
  own: boolean;
}

/** The answer to giving or taking back an anchor: also the title's all-time and last-7-days counts. */
export interface AnchorChange extends AnchorState {
  total: number;
  recent: number;
}

/** A leaderboard row: a title, with its all-time anchors and those of the last 7 days. */
export interface Rank {
  kind: TitleKind;
  id: number;
  title: string;
  year: number;
  poster: string | null;
  anchors: number;
  recent: number;
  anchored: boolean;
  added_by: string | null;
  play_url: string | null;
  app_url: string | null;
}

export function getDeck(signal?: AbortSignal): Promise<DeckCard[]> {
  return call<DeckCard[]>('/deck', { signal });
}

export function getLeaderboard(): Promise<Rank[]> {
  return call<Rank[]>('/deck/leaderboard');
}

/** The states of many titles at once; ids are "movie:<tmdb id>" or "series:<tvdb id>". */
export function getAnchors(ids: string[]): Promise<Record<string, AnchorState>> {
  return call<Record<string, AnchorState>>(`/deck/anchors?ids=${ids.join(',')}`);
}

export function setAnchor(kind: TitleKind, id: number, on: boolean): Promise<AnchorChange> {
  return call<AnchorChange>(`/deck/anchor/${kind}/${id}`, { method: on ? 'PUT' : 'DELETE' });
}

export function getDeckSetting(): Promise<{ show_name: boolean }> {
  return call<{ show_name: boolean }>('/me/deck');
}

export function setDeckSetting(showName: boolean): Promise<{ show_name: boolean }> {
  return call<{ show_name: boolean }>('/me/deck', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ show_name: showName }),
  });
}

// Guest guide (admins).

export interface GuideBlock {
  kind: 'text' | 'muted' | 'button' | 'outline' | 'steps' | 'card' | 'warning' | 'bubble' | 'address' | 'heading';
  /** **Double asterisks** mark bold. */
  text: string;
  title: string;
  url: string;
  items: string[];
}

export interface GuidePage {
  cover: boolean;
  label: string;
  title: string;
  blocks: GuideBlock[];
}

export interface GuideDetails {
  connection: 'tailscale' | 'web';
  device: string;
  spyglass: string;
  jellyfin: string;
}

const guideQuery = (d: GuideDetails) => new URLSearchParams({ ...d }).toString();

export function getGuide(details: GuideDetails, signal?: AbortSignal): Promise<GuidePage[]> {
  return call<GuidePage[]>(`/admin/guide?${guideQuery(details)}`, { signal });
}

/** The same pages as a PDF to send to a guest. */
export async function getGuidePdf(details: GuideDetails, signal?: AbortSignal): Promise<File> {
  const res = await fetch(`/api/admin/guide.pdf?${guideQuery(details)}`, { credentials: 'same-origin', signal });
  if (!res.ok) throw new ApiError(res.status, "Couldn't make the PDF. Check the details and try again.");
  return new File([await res.blob()], 'Spyglass guest guide.pdf', { type: 'application/pdf' });
}

// First-time setup. Every step sends the one-time code from the server's log.

export interface JellyfinFound {
  server: string;
  version: string;
  admin: string;
}

export interface ArrFound {
  version: string;
  root_folders: string[];
  profiles: { id: number; name: string }[];
}

export interface ArrChoice {
  guest_root: string;
  main_root: string;
  guest_profile: number;
  main_profile: number;
}

export interface SetupAnswers {
  jellyfin_public_url: string;
  spyglass_url: string;
  timezone: string;
  radarr: ArrChoice;
  sonarr: ArrChoice;
  use_seerr: boolean;
}

function setupCall<T>(path: string, code: string, body: unknown = {}): Promise<T> {
  return call<T>(`/setup/${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Setup-Code': code },
    body: JSON.stringify(body),
  });
}

/** Whether this server still waits for its first-time setup. */
export function getSetup(): Promise<{ needed: boolean }> {
  return call<{ needed: boolean }>('/setup');
}

export function checkSetupCode(code: string): Promise<void> {
  return setupCall<void>('code', code);
}

export function connectJellyfin(code: string, url: string, username: string, password: string): Promise<JellyfinFound> {
  return setupCall<JellyfinFound>('jellyfin', code, { url, username, password });
}

export function connectArr(code: string, kind: 'radarr' | 'sonarr', url: string, apiKey: string): Promise<ArrFound> {
  return setupCall<ArrFound>(`arr/${kind}`, code, { url, api_key: apiKey });
}

export function connectSeerr(code: string, url: string, apiKey: string): Promise<void> {
  return setupCall<void>('seerr', code, { url, api_key: apiKey });
}

export function finishSetup(code: string, answers: SetupAnswers): Promise<{ guest_drive_online: boolean; notifications: boolean }> {
  return setupCall('finish', code, answers);
}
