import { useSyncExternalStore } from 'react';
import { language, subscribe } from './index.js';

/**
 * Draws the component again when the language changes. The app asks once at the
 * top and everything below it follows; what sits above the app, or is
 * memoised, asks for itself.
 */
export const useLanguage = () => useSyncExternalStore(subscribe, language);
