// The same title can sit in several Spyglass lists at once (rows, search results, the title page), each
// with its own object. These find every copy, so a request or ask shows on all of them. Plain JS so
// `node --test` can check it.

const sameTitle = (a, b) =>
  a.kind === b.kind &&
  ((a.tmdb_id != null && a.tmdb_id === b.tmdb_id) || (a.tvdb_id != null && a.tvdb_id === b.tvdb_id));

/**
 * The copies of `title` in `hits` that still offer what is being asked for (their state is "request").
 * For a movie (`season` null): `items` are the movie hits. For a season: `items` are that season in
 * each copy, and `shows` the show hits themselves, which the server also reports as added afterwards.
 */
export function titleCopies(hits, title, season) {
  const same = hits.filter((h) => sameTitle(h, title));
  const open = (x) => x.state === 'request';
  if (season === null) return { items: same.filter(open), shows: [] };
  return {
    items: same.flatMap((h) => h.seasons.filter((s) => s.number === season && open(s))),
    shows: same.filter(open),
  };
}
