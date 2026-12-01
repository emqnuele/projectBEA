import React, { useEffect, useState } from 'react';
import { api } from '../../api';
import { maskStageUrl } from '../../lib/access';
import { Button } from '../../components/ui/controls';
import { useAuth } from '../../state/AuthProvider';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';
import { CopyField } from './parts';

/**
 * The address OBS draws her from.
 *
 * With sign-in on it carries a key, and this screen may well be on stream: the
 * key is copied without being shown, and can be replaced if it ever was.
 */
export function StageLink() {
    const { required } = useAuth();
    const dialog = useDialog();
    const toast = useToast();
    const [url, setUrl] = useState('');
    const [problem, setProblem] = useState('');

    useEffect(() => {
        if (!required) return;
        api.stageKey().then((answer) => setUrl(answer.url)).catch((e) => setProblem(e.message));
    }, [required]);

    if (!required) return <CopyField value={`${window.location.origin}/stage`} />;
    if (problem) return <p className="text-[12px] text-dim">The link could not be read: {problem}</p>;
    if (!url) return <p className="text-[12px] text-faint">Reading the link…</p>;

    const replace = async () => {
        const ok = await dialog.confirm({
            title: 'Replace the stage link?',
            message: 'The current one stops working at once, and OBS needs the new one pasted in.',
            confirmLabel: 'Replace the link',
            danger: true,
        });
        if (!ok) return;
        try {
            setUrl((await api.rotateStageKey()).url);
            toast.success('Link replaced', 'Paste the new one into OBS.');
        } catch (e) {
            toast.error('The link was not replaced', e.message);
        }
    };

    return (
        <div className="space-y-2">
            <CopyField
                value={url}
                masked={maskStageUrl(url)}
                help="Treat it like a password: whoever has it can watch her stage. It cannot change anything."
            />
            <Button size="sm" variant="ghost" onClick={replace}>Replace the link</Button>
        </div>
    );
}
