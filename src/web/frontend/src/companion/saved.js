/** A saved conversation as the same bubbles the live one uses. */

import { emptyTalk, talkReducer } from './talk.js';
import { t } from '../i18n/index.js';

export const savedItems = (rows) => talkReducer(emptyTalk, { type: 'history', rows }).items;

/** The conversation as plain text, one line each, for pasting somewhere else. */
export const transcriptText = (items, name) => items
    .filter((item) => item.who !== 'note' && item.text)
    .map((item) => `${item.who === 'you' ? t('saved.you') : name}: ${item.text}`)
    .join('\n');
