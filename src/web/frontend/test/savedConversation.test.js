import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { savedItems } from '../src/companion/saved.js';

describe('a saved conversation', () => {
    it('reads as bubbles without the speaker prefix', () => {
        const items = savedItems([
            { id: 1, session_id: 's', role: 'user', content: '[user] ciao', timestamp: 't' },
            { id: 2, session_id: 's', role: 'assistant', content: 'ei', timestamp: 't' },
        ]);

        assert.deepEqual(items.map((i) => [i.who, i.text]), [['you', 'ciao'], ['her', 'ei']]);
    });

    it('lines from a session file, which have no id, stay apart', () => {
        const items = savedItems([
            { session_id: 's', role: 'assistant', content: 'uno', timestamp: '1' },
            { session_id: 's', role: 'assistant', content: 'due', timestamp: '2' },
        ]);

        assert.equal(new Set(items.map((i) => i.key)).size, 2);
    });
});
