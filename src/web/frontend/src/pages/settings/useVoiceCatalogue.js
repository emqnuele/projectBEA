import { useEffect, useState } from 'react';
import { api, last } from '../../api';
import { enginesText, languagesText } from '../../i18n/engine.js';

const NOTHING = { languages: [], providers: [], presets: {}, lines: {} };

/** What the engine can speak, asked of the engine rather than copied here. */
export function useVoiceCatalogue() {
    const [catalogue, setCatalogue] = useState(() => last(() => api.voices()) ?? NOTHING);
    useEffect(() => {
        api.voices().then(setCatalogue).catch(() => { });
    }, []);
    return {
        ...catalogue,
        languages: languagesText(catalogue.languages),
        providers: enginesText('voices', catalogue.providers),
    };
}
