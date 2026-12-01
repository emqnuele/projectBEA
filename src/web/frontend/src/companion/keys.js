/** Whether a key press belongs to the page rather than to whatever has focus. */

const TYPING = new Set(['INPUT', 'TEXTAREA', 'SELECT']);
const PRESSABLE = new Set(['BUTTON', 'A', 'SUMMARY']);

export function isPageKey(target) {
    if (!target) return true;
    return !TYPING.has(target.tagName) && !PRESSABLE.has(target.tagName) && !target.isContentEditable;
}
