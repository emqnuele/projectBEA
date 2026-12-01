import React, { useState } from 'react';
import { api } from '../../api';
import { signInProblem } from '../../lib/access';
import { Button } from '../../components/ui/controls';
import { Field, SecretInput } from '../../components/ui/fields';
import { useAuth } from '../../state/AuthProvider';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { StageLink } from './StageLink';

/** The one password, the session in this browser, and the link OBS uses. */
export function AccessSection() {
    const { required } = useAuth();

    if (!required) {
        return (
            <Group title="Sign-in is off">
                <p className="text-[12px] leading-relaxed text-dim">
                    She only answers this machine, so nothing asks for a password. To reach her from
                    anywhere else, follow <code className="font-mono">docs/security/online.md</code>.
                </p>
            </Group>
        );
    }

    return (
        <>
            <ChangePassword />
            <ThisBrowser />
            <Group title="The OBS browser source">
                <StageLink />
            </Group>
        </>
    );
}

function ChangePassword() {
    const { refresh } = useAuth();
    const toast = useToast();
    const [current, setCurrent] = useState('');
    const [next, setNext] = useState('');
    const [repeat, setRepeat] = useState('');
    const [problem, setProblem] = useState('');
    const [busy, setBusy] = useState(false);

    const submit = async (event) => {
        event.preventDefault();
        if (next !== repeat) {
            setProblem('The two new passwords are not the same.');
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await api.changePassword(current, next);
            toast.success('Password changed', 'Sign in with the new one.');
            await refresh();
        } catch (e) {
            const wait = e.retryAfter ? ` Try again in ${e.retryAfter} s.` : '';
            setProblem(e.status === 403 ? 'The current password is not right.' : signInProblem(e) + wait);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Group
            title="Password"
            description="Changing it signs out every browser, this one included, and replaces the OBS link."
        >
            <form onSubmit={submit} className="space-y-4">
                <input type="text" name="username" autoComplete="username" value="owner" readOnly hidden />
                <Field label="Current password" htmlFor="current-password">
                    <SecretInput
                        id="current-password" autoComplete="current-password"
                        value={current} onChange={(e) => setCurrent(e.target.value)}
                    />
                </Field>
                <Field label="New password" htmlFor="new-password" help="At least 12 characters.">
                    <SecretInput
                        id="new-password" autoComplete="new-password"
                        value={next} onChange={(e) => setNext(e.target.value)}
                    />
                </Field>
                <Field label="Repeat the new password" htmlFor="repeat-password">
                    <SecretInput
                        id="repeat-password" autoComplete="new-password"
                        value={repeat} onChange={(e) => setRepeat(e.target.value)}
                    />
                </Field>
                <p role="alert" className="text-[12px] empty:hidden" style={{ color: 'var(--flux-err)' }}>
                    {problem}
                </p>
                <Button
                    type="submit" size="sm" variant="primary" loading={busy}
                    disabled={!current || !next || !repeat}
                >
                    Change the password
                </Button>
            </form>
        </Group>
    );
}

function ThisBrowser() {
    const { signOut } = useAuth();
    const toast = useToast();

    const leave = async () => {
        try {
            await signOut();
        } catch (e) {
            toast.error('You are still signed in', e.message);
        }
    };

    return (
        <Group title="This browser" description="Sessions end by themselves after 12 hours unused, or 7 days.">
            <Button size="sm" variant="outline" onClick={leave}>Sign out</Button>
        </Group>
    );
}
