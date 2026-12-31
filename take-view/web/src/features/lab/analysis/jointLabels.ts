/** Display identity only. All data keys, navigation and masks retain logical ch. */
export function jointNumber(ch: number, ids?: readonly number[]): string {
  return ids?.[ch] == null ? String(ch) : "ID " + ids[ch];
}

export function jointLabel(ch: number, names: readonly string[], ids?: readonly number[]): string {
  return (jointNumber(ch, ids) + " " + (names[ch] ?? "")).trim();
}

/** Keep the original ch visible for protocol/debugging; add the recorded ID. */
export function eventLabel(text: string, ids?: readonly number[]): string {
  if (!ids) return text;
  return text.replace(/\bch=(\d+)\b/g, (match, ch: string) =>
    ids[Number(ch)] == null ? match : `ID ${ids[Number(ch)]} (${match})`);
}
