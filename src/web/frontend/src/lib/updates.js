/** Which new version is worth offering, and which one was put off. */

export const offered = (status, dismissed) => Boolean(status?.available) && !dismissed.has(status?.latest);

// a new set every time: react only draws again for a value it has not seen
export const putOff = (dismissed, sha) => new Set(dismissed).add(sha);
