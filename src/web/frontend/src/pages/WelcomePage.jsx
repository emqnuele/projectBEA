import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Check } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { SERVICES, guessLanguage, keyNote, looksWhole, serviceOf } from '../lib/welcome';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Field, SecretInput, Select, TextInput } from '../components/ui/fields';
import { Spinner } from '../components/ui/feedback';
import { OpenSite, Problem, Step } from '../components/ui/steps';
import { useBrain } from '../state/BrainProvider';
import { chooseLanguage, t, tryLanguage } from '../i18n/index.js';
import { said } from '../i18n/engine.js';
import { Rich } from '../i18n/Rich';

/**
 * The first run, and the way back when a key stops working.
 *
 * Two questions, because everything else has a default that works: what she
 * should call you, and a key for the model she thinks with. The key is tried
 * the moment it is pasted, so a wrong one is found out here and not in the
 * first conversation.
 */
export default function WelcomePage() {
    const [state, setState] = useState(null);
    const [failed, setFailed] = useState('');
    const [step, setStep] = useState(null);

    const load = useCallback(() => {
        setFailed('');
        api.welcome().then((found) => {
            setState(found);
            // she has a mind already: only the key is being changed
            setStep((now) => now || (found.needed && !found.owner ? 'you' : 'mind'));
        }).catch((e) => setFailed(e.message));
    }, []);
    useEffect(load, [load]);
    useEffect(() => () => tryLanguage(''), []);

    return (
        <main className="h-full overflow-y-auto p-4 sm:p-6">
            <div className="grid min-h-full place-items-center">
                <Glass className="w-full max-w-lg rounded-b4 p-6 sm:p-9">
                    {!state && !failed && <div className="grid place-items-center py-16"><Spinner size={22} /></div>}
                    {failed && (
                        <div role="alert" className="py-8 text-center">
                            <p className="text-[15px] text-text">{failed}</p>
                            <Button className="mt-4" variant="outline" onClick={load}>{t('common.tryAgain')}</Button>
                        </div>
                    )}
                    {state && step === 'you' && <You state={state} onDone={(you) => { chooseLanguage(you.language); setState({ ...state, ...you }); setStep('mind'); }} />}
                    {state && step === 'mind' && <Mind state={state} onBack={state.needed ? () => setStep('you') : null} />}
                </Glass>
            </div>
        </main>
    );
}

function Title({ step, children, text }) {
    return (
        <header className="flex items-center gap-4">
            <img src="/bea.png" alt="" width="72" height="72" className="h-[72px] w-[72px] shrink-0 rounded-b3" />
            <div className="min-w-0">
                {step && <p className="text-[12px] text-dim">{t('welcome.stepOf2', { step })}</p>}
                <h1 className="font-display text-[26px] font-extrabold leading-tight tracking-tight text-text">{children}</h1>
                {text && <p className="mt-1 text-[14px] leading-snug text-dim">{text}</p>}
            </div>
        </header>
    );
}

function You({ state, onDone }) {
    const chosen = state.language !== 'auto' ? state.language : guessLanguage(navigator.languages, state.languages);
    const [language, setLanguage] = useState(chosen);
    const [owner, setOwner] = useState(state.owner);
    const [busy, setBusy] = useState(false);
    const [problem, setProblem] = useState('');
    // the page speaks the language being picked, before it is saved
    useEffect(() => { tryLanguage(language); }, [language]);

    const submit = async (event) => {
        event.preventDefault();
        setBusy(true);
        setProblem('');
        try {
            await api.welcomeYou({ language, owner: owner.trim() });
            onDone({ language, owner: owner.trim() });
        } catch (e) {
            setProblem(e.message);
            setBusy(false);
        }
    };

    return (
        <form onSubmit={submit}>
            <Title step={1} text={t('welcome.twoShortStepsAndYou')}>{t('welcome.thisIsBea')}</Title>
            <div className="mt-7 space-y-5">
                <Field label={t('welcome.yourLanguage')} htmlFor="language">
                    <Select id="language" value={language} onChange={(e) => setLanguage(e.target.value)} className="h-11 text-[15px]">
                        {state.languages.map((entry) => <option key={entry.code} value={entry.code}>{entry.label}</option>)}
                    </Select>
                </Field>
                <Field label={t('welcome.whatShouldSheCallYou')} htmlFor="owner" help={t('welcome.aNameOrANickname')}>
                    <TextInput
                        id="owner" autoFocus maxLength={60} autoComplete="given-name" className="h-11 text-[15px]"
                        value={owner} onChange={(e) => setOwner(e.target.value)}
                    />
                </Field>
            </div>
            <Problem>{problem}</Problem>
            <Button type="submit" variant="primary" size="lg" className="mt-6 w-full" loading={busy}>
                {t('common.next')} <ArrowRight size={16} />
            </Button>
        </form>
    );
}

function Mind({ state, onBack }) {
    const navigate = useNavigate();
    const { refreshStatus, refreshOverview } = useBrain();
    const known = serviceOf(state.provider) ? state.provider : 'google';
    // a first run is shown the free one; whoever is fixing a key sees their own service
    const [service, setService] = useState(state.needed ? 'google' : known);
    const [more, setMore] = useState(!state.needed && !['google', 'openrouter'].includes(known));

    const enter = async () => {
        await Promise.all([refreshStatus(), refreshOverview()]);
        navigate('/dashboard/companion', { replace: true });
    };

    const shown = more ? SERVICES : SERVICES.slice(0, 2);
    return (
        <div>
            <Title
                step={state.needed ? 2 : null}
                text={state.needed
                    ? t('welcome.sheThinksWithAnAi')
                    : t('welcome.pasteANewKeyAnd')}
            >
                {state.needed ? t('welcome.giveHerAMind') : t('welcome.aNewKeyForHer')}
            </Title>

            <div role="radiogroup" aria-label={t('welcome.whereTheKeyComesFrom')} className="mt-6 grid gap-2 sm:grid-cols-2">
                {shown.map((entry) => (
                    <Choice key={entry.id} name={entry.name} price={entry.price} note={entry.note}
                        chosen={service === entry.id} onChoose={() => setService(entry.id)} />
                ))}
                {more && (
                    <Choice name="This computer" price={t('welcome.freePrivate')} note={t('welcome.usesOllamaNeedsAPowerful')}
                        chosen={service === 'local'} onChoose={() => setService('local')} />
                )}
            </div>
            {!more && (
                <button type="button" onClick={() => setMore(true)} className="mt-2.5 text-[13px] text-dim underline underline-offset-2 hover:text-text">
                    {t('welcome.iUseSomethingElse')}
                </button>
            )}

            {service === 'local'
                ? <Local state={state} onDone={enter} />
                : <Key key={service} service={serviceOf(service)} onOther={setService} onDone={enter} />}

            <footer className="mt-6 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line pt-4 text-[13px] text-dim">
                {onBack
                    ? <button type="button" onClick={onBack} className="hover:text-text">{t('common.back')}</button>
                    : <Link to="/dashboard/companion" className="hover:text-text">{t('common.notNow')}</Link>}
                <Link to="/dashboard/settings/engine" className="hover:text-text">{t('welcome.setEverythingUpByHand')}</Link>
            </footer>
        </div>
    );
}

function Choice({ name, price, note, chosen, onChoose }) {
    return (
        <button
            type="button" role="radio" aria-checked={chosen} onClick={onChoose}
            className={cn(
                'rounded-b2 border p-3.5 text-left transition-colors',
                chosen ? 'border-line-strong bg-fill-3' : 'border-line hover:bg-fill-2',
            )}
        >
            <span className="flex items-center gap-2">
                <span className="text-[14px] font-semibold text-text">{name}</span>
                <span className="text-[12px] text-dim">{price}</span>
                {chosen && <Check size={15} className="ml-auto shrink-0" style={{ color: 'var(--vital)' }} aria-hidden="true" />}
            </span>
            <span className="mt-1 block text-[12px] leading-snug text-dim">{note}</span>
        </button>
    );
}

function Key({ service, onOther, onDone }) {
    const [key, setKey] = useState('');
    const [busy, setBusy] = useState(false);
    const [answer, setAnswer] = useState(null);
    const trying = useRef(false);

    const attempt = useCallback(async (text) => {
        if (trying.current) return;
        trying.current = true;
        setBusy(true);
        setAnswer(null);
        try {
            const said = await api.welcomeMind({ provider: service.id, key: text });
            if (said.ok) {
                await onDone();
                return;
            }
            setAnswer(said);
        } catch (e) {
            setAnswer({ message: e.message });
        } finally {
            trying.current = false;
            setBusy(false);
        }
    }, [service.id, onDone]);

    const payer = serviceOf(answer?.provider) || service;
    return (
        <form
            className="mt-5"
            onSubmit={(event) => { event.preventDefault(); attempt(key); }}
        >
            <ol className="space-y-3 text-[14px] leading-snug text-text">
                <Step n={1}>
                    <OpenSite href={service.page}>{t('welcome.open', { pageName: service.pageName })}</OpenSite>
                </Step>
                {service.steps.map((text, index) => <Step key={text} n={index + 2}>{text}</Step>)}
                <Step n={service.steps.length + 2}>
                    <label htmlFor="key">{t('welcome.comeBackHereAndPaste')}</label>
                    <SecretInput
                        id="key" value={key} placeholder={service.prefix} disabled={busy}
                        className="mt-2 h-11 text-[14px]"
                        onChange={(e) => { setKey(e.target.value); setAnswer(null); }}
                        // a paste is the whole answer: nobody should have to find a button after it
                        onPaste={(e) => {
                            const text = e.clipboardData.getData('text');
                            if (!looksWhole(text)) return;
                            e.preventDefault();
                            setKey(text.trim());
                            attempt(text);
                        }}
                    />
                    <p aria-live="polite" className="mt-1.5 text-[12px] text-dim empty:hidden">
                        {busy ? t('welcome.tryingItAFewSeconds') : keyNote(key)}
                    </p>
                </Step>
            </ol>
            <Problem detail={answer?.detail}>
                {said(answer?.message)}
                {answer?.outcome === 'no_credit' && payer.credits && (
                    <>{' '}<a href={payer.credits} target="_blank" rel="noreferrer" className="font-semibold text-text underline underline-offset-2">{t('welcome.openTheirCreditPage')}</a></>
                )}
                {answer?.provider && answer.provider !== service.id && (
                    <>{' '}<button type="button" onClick={() => onOther(answer.provider)} className="font-semibold text-text underline underline-offset-2">{t('welcome.showTheStepsFor', { name: payer.name })}</button></>
                )}
            </Problem>
            <Button type="submit" variant="primary" size="lg" className="mt-5 w-full" loading={busy} disabled={!key.trim()}>
                {busy ? t('welcome.tryingTheKey') : t('welcome.startTalking')}
            </Button>
        </form>
    );
}

function Local({ state, onDone }) {
    const [models, setModels] = useState(state.local_models);
    const [model, setModel] = useState(state.local_models?.[0] || '');
    const [busy, setBusy] = useState(false);
    const [answer, setAnswer] = useState(null);

    const look = useCallback(async () => {
        setBusy(true);
        try {
            const found = (await api.welcomeLocal()).models;
            setModels(found);
            setModel((now) => now || found?.[0] || '');
        } catch (e) {
            setAnswer({ message: e.message });
        } finally {
            setBusy(false);
        }
    }, []);
    useEffect(() => { if (!models?.length) look(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

    const submit = async (event) => {
        event.preventDefault();
        setBusy(true);
        setAnswer(null);
        try {
            const said = await api.welcomeMind({ provider: 'local', model });
            if (said.ok) {
                await onDone();
                return;
            }
            setAnswer(said);
        } catch (e) {
            setAnswer({ message: e.message });
        }
        setBusy(false);
    };

    if (!models?.length) {
        return (
            <div className="mt-5 text-[14px] leading-snug text-text">
                <ol className="space-y-3">
                    <Step n={1}>
                        <OpenSite href="https://ollama.com/download">{t('welcome.getOllama')}</OpenSite>
                        <span className="mt-1.5 block text-[12px] text-dim">{models ? t('welcome.itIsRunningHereAlready') : t('welcome.installItAndLeaveIt')}</span>
                    </Step>
                    <Step n={2}><Rich id="welcome.inOllamaPickTheModel" tags={{ b: (text) => <strong>{text}</strong> }} /></Step>
                </ol>
                <Problem>{said(answer?.message)}</Problem>
                <Button variant="outline" size="lg" className="mt-5 w-full" loading={busy} onClick={look}>{t('welcome.iDidItLookAgain')}</Button>
            </div>
        );
    }

    return (
        <form onSubmit={submit} className="mt-5">
            <Field label={t('common.model')} htmlFor="model" help={t('welcome.sheAnswersAsWellAs')}>
                <Select id="model" value={model} onChange={(e) => setModel(e.target.value)} className="h-11 text-[15px]">
                    {models.map((name) => <option key={name} value={name}>{name}</option>)}
                </Select>
            </Field>
            <Problem detail={answer?.detail}>{said(answer?.message)}</Problem>
            <Button type="submit" variant="primary" size="lg" className="mt-5 w-full" loading={busy}>
                {busy ? t('welcome.wakingTheModelTheFirst') : t('welcome.startTalking')}
            </Button>
        </form>
    );
}
