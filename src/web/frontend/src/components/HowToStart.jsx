import React from 'react';
import { Rich } from '../i18n/Rich';

/** The one sentence for when she is off, said the same way wherever it is needed. */
export function HowToStart() {
    return (
        <>
            <Rich id="howToStart.openHerFromHerIcon" tags={{ code: (text) => <code className="font-mono text-text">{text}</code> }} />
        </>
    );
}
