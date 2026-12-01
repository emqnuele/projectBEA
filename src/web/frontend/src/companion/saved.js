/** A saved conversation as the same bubbles the live one uses. */

import { emptyTalk, talkReducer } from './talk.js';

export const savedItems = (rows) => talkReducer(emptyTalk, { type: 'history', rows }).items;
