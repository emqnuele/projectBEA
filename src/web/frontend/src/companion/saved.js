/** What was said on a day, as the same bubbles the live chat uses. */

import { emptyTalk, talkReducer } from './talk.js';
import { t } from '../i18n/index.js';

export const savedItems = (rows) => talkReducer(emptyTalk, { type: 'history', rows }).items;

/** Whoever wrote a line that is not hers. Without a name set, the owner is `user`. */
export const nameIn = (item) => (item.name && item.name !== 'user' ? item.name : t('saved.you'));

/** The conversation as plain text, one line each, for pasting somewhere else. */
export const transcriptText = (items, name) => items
    .filter((item) => item.who !== 'note' && item.text)
    .map((item) => `${item.who === 'you' ? nameIn(item) : name}: ${item.text}`)
    .join('\n');
