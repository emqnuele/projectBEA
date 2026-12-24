import { Fragment } from 'react';
import { t } from './index.js';
import { pieces } from './pieces.js';

/**
 * A text with something inside it: a link, a word in bold, a bit of code.
 *
 * The sentence stays whole in the language file, as `Open <link>her page</link>`,
 * because where the link falls is up to the language. `tags` says how each one
 * is drawn, given the words inside it.
 */
export function Rich({ id, values, tags }) {
    return pieces(t(id, values)).map((piece, index) => (
        <Fragment key={index}>{piece.tag && tags[piece.tag] ? tags[piece.tag](piece.text) : piece.text}</Fragment>
    ));
}
