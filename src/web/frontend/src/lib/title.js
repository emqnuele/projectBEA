// only the states worth noticing from another tab
const MARKS = { speaking: '●', thinking: '…', sleeping: '☾' };

export function pageTitle(page, presence, name, offline = false) {
    const mark = offline ? '⚠' : MARKS[presence];
    return `${mark ? `${mark} ` : ''}${page} · ${name}`;
}
