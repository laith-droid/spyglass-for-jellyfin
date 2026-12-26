// TV mode's on-screen letter grid: the keys (A-Z, 0-9, then space, delete and clear) and what each does to
// the query. Six columns, so the 36 characters make six full rows and the three actions a seventh.

export const COLUMNS = 6;
export const CHARACTERS = [...'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'];
export const ACTIONS = ['space', 'delete', 'clear'];

/** The query after a key: a character is added, space never leads or doubles, delete drops the last one. */
export function press(query, key) {
  if (key === 'clear') return '';
  if (key === 'delete') return query.slice(0, -1);
  if (key === 'space') return query === '' || query.endsWith(' ') ? query : `${query} `;
  return CHARACTERS.includes(key) ? query + key : query;
}
