import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, last } from '../api';
import { useToast } from '../state/ToastProvider';
import { Button } from '../components/ui/controls';
import { arriving, bodyOffer, downloadState } from './bodyOffer';
import { t } from '../i18n/index.js';

const POLL_EVERY = 500;
const megabytes = (bytes) => t('bodyPicker.mb', { value: Math.round(bytes / 1e6) });

/** Two clicks from a text box to somebody standing there. */
export default function BodyPicker({ name, config, onChanged }) {
    const toast = useToast();
    const [library, setLibrary] = useState(() => last(() => api.library()) ?? null);
    const [fetching, setFetching] = useState(false);

    useEffect(() => {
        let current = true;
        api.library().then((l) => { if (current) setLibrary(l); }).catch(() => {});
        return () => { current = false; };
    }, []);

    const offer = bodyOffer(config, library);
    const coming = !fetching && offer.kind !== 'settings' ? arriving(library) : null;

    // the first run sends for one on its own: say so, and show her the moment she has it
    const travelling = Boolean(coming);
    useEffect(() => {
        if (!travelling) return undefined;
        const timer = setInterval(async () => {
            const next = await api.library().catch(() => null);
            if (!next) return;
            setLibrary(next);
            if (!arriving(next)) await onChanged();
        }, 1000);
        return () => clearInterval(timer);
    }, [travelling, onChanged]);

    const putOnStage = async (modelId) => {
        await api.librarySelect(modelId);
        await onChanged();
    };

    const fetchAndUse = async () => {
        setFetching(true);
        try {
            const missing = offer.assets.filter((a) => !a.installed);
            for (const asset of missing) await api.libraryDownload(asset.id);
            const ids = missing.map((a) => a.id);
            for (;;) {
                const result = downloadState(ids, await api.libraryDownloads());
                if (result.state === 'failed') throw new Error(result.message);
                if (result.state === 'done') break;
                await new Promise((resolve) => { setTimeout(resolve, POLL_EVERY); });
            }
            await putOnStage(offer.model.file);
        } catch (e) {
            toast.error(t('bodyPicker.didNotGetTheBody', { name }), e.message);
        } finally {
            setFetching(false);
        }
    };

    return (
        <div className="absolute inset-x-0 bottom-2 top-20 flex flex-col items-center gap-3 overflow-y-auto px-6 text-center [justify-content:safe_center]">
            <span className="grid h-24 w-24 shrink-0 place-items-center max-lg:hidden rounded-full border border-line-strong bg-fill-2 font-display text-4xl font-extrabold text-text">
                {name.slice(0, 1).toUpperCase()}
            </span>
            <p role="status" className="max-w-xs text-[13px] leading-relaxed text-dim">
                {coming
                    ? t('bodyPicker.isGettingDressedYouCan', { name, value: Math.round(coming.part * 100) })
                    : t('bodyPicker.hasNoBodyToShow', { name })}
            </p>
            {!coming && offer.kind === 'use' && (
                <Button
                    variant="outline"
                    onClick={() => putOnStage(offer.model.id).catch((e) => toast.error(t('bodyPicker.didNotGetTheBody', { name }), e.message))}
                >
                    {t('bodyPicker.use', { name: offer.model.name })}
                </Button>
            )}
            {!coming && offer.kind === 'download' && (
                <>
                    <Button variant="outline" loading={fetching} onClick={fetchAndUse}>
                        {fetching ? t('bodyPicker.downloading') : t('bodyPicker.downloadTheSampleBody', { size: megabytes(offer.size) })}
                    </Button>
                    <p className="max-w-xs text-[12px] text-faint">{offer.model.licence}</p>
                </>
            )}
            {!coming && <Link to="/dashboard/settings/stream" className="text-[12px] text-dim underline underline-offset-2 hover:text-text">
                {t('bodyPicker.chooseAnotherInStreamSettings')}
            </Link>}
        </div>
    );
}
