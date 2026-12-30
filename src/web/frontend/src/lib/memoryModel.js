import { locale, t } from '../i18n/index.js';

/** A change of the memory model, as the engine tells it. */
const GOING = ['downloading', 'loading', 'waiting', 'reading'];

export const isGoing = (change) => GOING.includes(change?.state);

/** What it is doing right now, in words. */
export function changeText(change) {
    const number = (n) => (n || 0).toLocaleString(locale());
    switch (change?.state) {
        case 'downloading': return t('settingsMemoryModel.downloading');
        case 'loading': return t('settingsMemoryModel.gettingReady');
        case 'waiting': return t('settingsMemoryModel.waiting');
        case 'reading': return t('settingsMemoryModel.reading', { read: number(change.read), total: number(change.total) });
        default: return '';
    }
}
