import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check } from 'lucide-react';
import { api, last } from '../api';
import { discordProgress, wholeToken } from '../lib/discord';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { SecretInput } from '../components/ui/fields';
import { Spinner } from '../components/ui/feedback';
import { OpenSite, Problem, Step } from '../components/ui/steps';
import { t } from '../i18n/index.js';
import { said } from '../i18n/engine.js';
import { Rich } from '../i18n/Rich';

const PORTAL = 'https://discord.com/developers/applications?new_application=true';
const LOOK_AGAIN_MS = 3000;

/** From nothing to talking in a server: a token to paste, a server to choose. */
export default function DiscordPage() {
    const [state, setState] = useState(() => last(() => api.discord()) ?? null);
    const [failed, setFailed] = useState('');
    const [changing, setChanging] = useState(false);

    const load = useCallback(() => api.discord()
        .then((found) => { setState(found); setFailed(''); })
        .catch((e) => setFailed(e.message)), []);

    // she is being invited on discord's own page: what changes there shows here
    useEffect(() => {
        load();
        const timer = setInterval(load, LOOK_AGAIN_MS);
        return () => clearInterval(timer);
    }, [load]);

    return (
        <div className="h-full overflow-y-auto pr-0.5">
            <Glass quiet className="mx-auto max-w-2xl rounded-b3 p-5 sm:p-8">
                <h1 className="font-display text-2xl font-extrabold tracking-tight text-text">{t('discord.bringHerToDiscord')}</h1>
                <p className="mt-1.5 max-w-prose text-[14px] leading-relaxed text-dim">
                    {t('discord.onDiscordSheHasAn')}
                </p>
                {!state && !failed && <div className="grid place-items-center py-12"><Spinner size={20} /></div>}
                {failed && <Problem>{failed}</Problem>}
                {state && (!state.has_token || changing || (state.trouble && !state.bot)
                    ? <Token trouble={changing ? '' : state.trouble} onDone={(next) => { setState(next); setChanging(false); }} />
                    : <Invite state={state} onChange={() => setChanging(true)} onRetry={load} />)}
            </Glass>
        </div>
    );
}

function Token({ trouble, onDone }) {
    const [token, setToken] = useState('');
    const [busy, setBusy] = useState(false);
    const [problem, setProblem] = useState(trouble);
    const trying = useRef(false);

    const attempt = async (text) => {
        if (trying.current) return;
        trying.current = true;
        setBusy(true);
        setProblem('');
        try {
            const answer = await api.connectDiscord(text);
            if (answer.ok) onDone(answer);
            else setProblem(answer.message);
        } catch (e) {
            setProblem(e.message);
        } finally {
            trying.current = false;
            setBusy(false);
        }
    };

    return (
        <form className="mt-6" onSubmit={(event) => { event.preventDefault(); attempt(token); }}>
            <ol className="space-y-4 text-[14px] leading-snug text-text">
                <Step n={1}><OpenSite href={PORTAL}>{t('discord.openDiscordsPageForBots')}</OpenSite></Step>
                <Step n={2}><Rich id="discord.signInIfItAsks" tags={{ b: (text) => <strong>{text}</strong> }} /></Step>
                <Step n={3}><Rich id="discord.inTheMenuOnThe" tags={{ b: (text) => <strong>{text}</strong>, b2: (text) => <strong>{text}</strong> }} /></Step>
                <Step n={4}>
                    <label htmlFor="token">{t('discord.comeBackHereAndPaste')}</label>
                    <SecretInput
                        id="token" value={token} disabled={busy} className="mt-2 h-11 text-[14px]"
                        onChange={(e) => { setToken(e.target.value); setProblem(''); }}
                        onPaste={(e) => {
                            const text = e.clipboardData.getData('text');
                            if (!wholeToken(text)) return;
                            e.preventDefault();
                            setToken(text.trim());
                            attempt(text);
                        }}
                    />
                    <p aria-live="polite" className="mt-1.5 text-[12px] text-dim">
                        {busy ? t('discord.askingDiscordAFewSeconds') : t('discord.itIsThePasswordOf')}
                    </p>
                </Step>
            </ol>
            <Problem>{said(problem)}</Problem>
            <Button type="submit" variant="primary" size="lg" className="mt-5" loading={busy} disabled={!token.trim()}>{t('discord.connectHer')}</Button>
        </form>
    );
}

function Invite({ state, onChange, onRetry }) {
    const [busy, setBusy] = useState(false);
    const [problem, setProblem] = useState('');
    const rows = discordProgress(state);
    const there = state.servers.length > 0;

    const turnOn = async () => {
        setBusy(true);
        setProblem('');
        try {
            await api.toggleSkill('discord', false);
            await api.toggleSkill('discord', true);
            await onRetry();
        } catch (e) {
            setProblem(e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="mt-6">
            <ul className="space-y-2.5 text-[14px] text-text" aria-live="polite">
                {rows.map((row) => (
                    <li key={row.id} className="flex items-start gap-3">
                        <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center">
                            {row.done ? <Check size={16} style={{ color: 'var(--vital)' }} aria-label={t('discord.done')} />
                                : row.working ? <Spinner size={14} />
                                    : <span className="h-2 w-2 rounded-full border border-line-strong" />}
                        </span>
                        <span>
                            {row.label}
                            {row.note && <span className="block text-[12px] text-dim">{row.note}</span>}
                        </span>
                    </li>
                ))}
            </ul>

            <Problem>{said(problem || state.trouble)}</Problem>
            {(state.state === 'off' || state.state === 'failed') && (
                <Button variant="primary" className="mt-4" loading={busy} onClick={turnOn}>
                    {state.state === 'off' ? t('discord.turnDiscordOn') : t('common.tryAgain')}
                </Button>
            )}

            {state.bot && !state.bot.reads_messages && (
                <Problem>
                    <Rich id="discord.discordDoesNotLetHer" tags={{ link: (text) => <a className="font-semibold underline underline-offset-2" href={state.bot.portal} target="_blank" rel="noreferrer">{text}</a>, b: (text) => <strong>{text}</strong> }} />
                </Problem>
            )}

            {state.bot && (
                <div className="mt-5">
                    <a
                        href={state.bot.invite} target="_blank" rel="noreferrer"
                        className={there
                            ? 'text-[13px] text-dim underline underline-offset-2 hover:text-text'
                            : 'inline-flex h-11 items-center rounded-b2 bg-text px-5 text-[14px] font-semibold text-bg'}
                    >
                        {there ? t('discord.addHerToAnotherServer') : t('discord.chooseAServerForHer')}
                    </a>
                    {!there && (
                        <p className="mt-2 max-w-prose text-[13px] leading-snug text-dim">
                            {t('discord.pickOneOfYoursAnd')}
                        </p>
                    )}
                </div>
            )}

            {there && (
                <section className="mt-6 border-t border-line pt-5 text-[14px] leading-relaxed text-text">
                    <h2 className="font-display text-[15px] font-semibold">{t('discord.howToTalkToHer')}</h2>
                    <ul className="mt-2 list-disc space-y-1.5 pl-5">
                        <li><Rich id="discord.inAChannelWrite" values={{ name: state.bot?.name || 'Bea' }} tags={{ b: (text) => <strong>{text}</strong> }} /></li>
                        <li><Rich id="discord.forAVoiceCallEnter" tags={{ b: (text) => <strong>{text}</strong>, b2: (text) => <strong>{text}</strong> }} /></li>
                    </ul>
                    {!state.can_hear && (
                        <p className="mt-3 text-[13px] text-dim">
                            <Rich id="discord.sheCannotHearYetPress" tags={{ link: (text) => <Link className="underline underline-offset-2 hover:text-text" to="/dashboard/companion">{text}</Link> }} />
                        </p>
                    )}
                    <p className="mt-3 text-[13px] text-dim">{t('discord.sheIsOnDiscordWhile')}</p>
                </section>
            )}

            <footer className="mt-6 flex flex-wrap gap-x-5 gap-y-2 border-t border-line pt-4 text-[13px] text-dim">
                <button type="button" onClick={onChange} className="hover:text-text">{t('discord.useAnotherToken')}</button>
                <Link to="/dashboard/settings/discord" className="hover:text-text">{t('discord.allDiscordSettings')}</Link>
            </footer>
        </div>
    );
}
