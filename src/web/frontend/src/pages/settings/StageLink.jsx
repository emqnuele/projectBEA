import React, { useEffect, useState } from 'react';
import { api } from '../../api';
import { maskStageUrl } from '../../lib/access';
import { Button } from '../../components/ui/controls';
import { useAuth } from '../../state/AuthProvider';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';
import { CopyField } from './parts';
import { t } from '../../i18n/index.js';

/**
 * The address OBS draws her from.
 *
 * With sign-in on it carries a key, and this screen may well be on stream: the
 * key is copied without being shown, and can be replaced if it ever was.
 */
export function StageLink() {
    const { exposed } = useAuth();
    const dialog = useDialog();
    const toast = useToast();
    const [url, setUrl] = useState('');
    const [problem, setProblem] = useState('');

    useEffect(() => {
        if (!exposed) return;
        api.stageKey().then((answer) => setUrl(answer.url)).catch((e) => setProblem(e.message));
    }, [exposed]);

    if (!exposed) return <CopyField value={`${window.location.origin}/stage`} />;
    if (problem) return <p className="text-[12px] text-dim">{t('settingsStageLink.theLinkCouldNotBe', { problem })}</p>;
    if (!url) return <p className="text-[12px] text-faint">{t('settingsStageLink.readingTheLink')}</p>;

    const replace = async () => {
        const ok = await dialog.confirm({
            title: t('settingsStageLink.replaceTheStageLink'),
            message: t('settingsStageLink.theCurrentOneStopsWorking'),
            confirmLabel: t('settingsStageLink.replaceTheLink'),
            danger: true,
        });
        if (!ok) return;
        try {
            setUrl((await api.rotateStageKey()).url);
            toast.success(t('settingsStageLink.linkReplaced'), t('settingsStageLink.pasteTheNewOneInto'));
        } catch (e) {
            toast.error(t('settingsStageLink.theLinkWasNotReplaced'), e.message);
        }
    };

    return (
        <div className="space-y-2">
            <CopyField
                value={url}
                masked={maskStageUrl(url)}
                help={t('settingsStageLink.treatItLikeAPassword')}
            />
            <Button size="sm" variant="ghost" onClick={replace}>{t('settingsStageLink.replaceTheLink')}</Button>
        </div>
    );
}
