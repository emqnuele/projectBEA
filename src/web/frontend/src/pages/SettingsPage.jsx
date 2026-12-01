import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, useNavigate, useParams } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { RotateCcw, Save } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { SETTINGS_GROUPS, SETTINGS_SECTIONS } from '../lib/nav';
import { useToast } from '../state/ToastProvider';
import { useBrain } from '../state/BrainProvider';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Skeleton } from '../components/ui/feedback';
import { Select } from '../components/ui/fields';
import { SECTIONS } from './settings/sections';
import { AccessSection } from './settings/AccessSection';
import { AppearanceSection } from './settings/AppearanceSection';

/**
 * One page, one config object, one save.
 *
 * The old version remounted itself on every category change and silently threw
 * away whatever you had typed. Sections are routes now, but the state lives
 * above them, so moving between sections keeps your edits and the save bar
 * follows you until you commit them.
 */
export default function SettingsPage() {
    const { section = 'mind' } = useParams();
    const navigate = useNavigate();
    const [config, setConfig] = useState(null);
    const [saved, setSaved] = useState(null);
    const [secrets, setSecrets] = useState({});
    const [devices, setDevices] = useState([]);
    const [saving, setSaving] = useState(false);

    const toast = useToast();
    const { refreshOverview } = useBrain();
    const loadedOnce = useRef(false);

    const loadSecrets = useCallback(() => {
        api.secrets().then(setSecrets).catch(() => { });
    }, []);

    const load = useCallback(async () => {
        try {
            const data = await api.config();
            setConfig(data);
            setSaved(JSON.stringify(data));
        } catch (e) {
            toast.error('Could not read the settings', e.message);
            setConfig({});
            setSaved('{}');
        }
        loadSecrets();
        api.audioDevices().then(setDevices).catch(() => setDevices([]));
    }, [toast, loadSecrets]);

    useEffect(() => {
        if (loadedOnce.current) return;
        loadedOnce.current = true;
        load();
    }, [load]);

    const dirty = useMemo(
        () => Boolean(config && saved && JSON.stringify(config) !== saved),
        [config, saved],
    );

    // leaving the tab with unsaved edits should cost a confirmation, not the edits
    useEffect(() => {
        if (!dirty) return undefined;
        const warn = (event) => { event.preventDefault(); event.returnValue = ''; };
        window.addEventListener('beforeunload', warn);
        return () => window.removeEventListener('beforeunload', warn);
    }, [dirty]);

    const update = useCallback((key, value) => {
        setConfig((prev) => ({ ...prev, [key]: value }));
    }, []);

    const updateSkill = useCallback((skill, key, value) => {
        setConfig((prev) => ({
            ...prev,
            skills: { ...prev.skills, [skill]: { ...prev.skills?.[skill], [key]: value } },
        }));
    }, []);

    const save = async () => {
        setSaving(true);
        try {
            const result = await api.saveConfig(config);
            if (result.restart_required) {
                toast.info('Saved — restart to apply', 'Switching provider needs the engine restarted.');
            } else {
                toast.success('Settings saved', 'She is already using them.');
            }
            (result.warnings || []).forEach((warning) => toast.info('Worth checking', warning));
            loadSecrets();
            await refreshOverview();
            // the page holds one object while embedded sections save their own:
            // read back what the server holds so the next save cannot write
            // values a section already replaced
            try {
                const fresh = await api.config();
                setConfig(fresh);
                setSaved(JSON.stringify(fresh));
            } catch { /* the save itself succeeded; this is just hygiene */ }
        } catch (e) {
            toast.error('Nothing was saved', e.message);
        } finally {
            setSaving(false);
        }
    };

    // a change the server already saved on its own (choosing a model): both copies take it,
    // so it neither reads as unsaved nor gets written back over by the next save
    const adoptSaved = useCallback((mutate) => {
        setConfig((prev) => mutate(prev));
        setSaved((prev) => (prev ? JSON.stringify(mutate(JSON.parse(prev))) : prev));
    }, []);

    const discard = () => {
        setConfig(JSON.parse(saved));
        toast.info('Changes discarded');
    };

    const current = SETTINGS_SECTIONS.find((s) => s.id === section) || SETTINGS_SECTIONS[0];
    // the two that save nothing into the config
    const own = { access: AccessSection, appearance: AppearanceSection };
    const Section = own[section] || SECTIONS[section];

    return (
        <div className="flex h-full min-h-0 gap-2.5">
            <Glass quiet className="hidden w-52 shrink-0 flex-col overflow-y-auto rounded-b3 p-2 lg:flex">
                <nav aria-label="Settings">
                    {SETTINGS_GROUPS.map((group) => (
                        <div key={group.label} className="mt-3 first:mt-0">
                            <p className="px-3 pb-1 text-[11px] font-semibold text-faint">{group.label}</p>
                            {group.sections.map((item) => (
                                <NavLink
                                    key={item.id}
                                    to={`/dashboard/settings/${item.id}`}
                                    title={item.hint}
                                    className={({ isActive }) => cn(
                                        'block rounded-b2 px-3 py-1 text-[13px] font-medium transition-colors',
                                        isActive || item.id === current.id
                                            ? 'bg-fill-3 text-text'
                                            : 'text-dim hover:bg-fill-2 hover:text-text',
                                    )}
                                >
                                    {item.label}
                                </NavLink>
                            ))}
                        </div>
                    ))}
                </nav>
            </Glass>

            <div className="flex min-w-0 flex-1 flex-col gap-2.5">
                <Glass quiet className="shrink-0 rounded-b3 p-2 lg:hidden">
                    <Select
                        aria-label="Settings section"
                        value={current.id}
                        onChange={(e) => navigate(`/dashboard/settings/${e.target.value}`)}
                    >
                        {SETTINGS_GROUPS.map((group) => (
                            <optgroup key={group.label} label={group.label}>
                                {group.sections.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                            </optgroup>
                        ))}
                    </Select>
                </Glass>

                <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">
                    <div className="mx-auto w-full max-w-2xl pb-24">
                        <header className="mb-5">
                            <h1 className="font-display text-2xl font-bold tracking-tight text-text">{current.label}</h1>
                            <p className="mt-1 text-[13px] text-dim">{current.hint}</p>
                        </header>

                        {config === null ? (
                            <div className="space-y-3">
                                <Skeleton className="h-24" />
                                <Skeleton className="h-40" />
                                <Skeleton className="h-32" />
                            </div>
                        ) : Section ? (
                            <Section
                                config={config}
                                update={update}
                                updateSkill={updateSkill}
                                secrets={secrets}
                                devices={devices}
                                setConfig={setConfig}
                                adoptSaved={adoptSaved}
                            />
                        ) : (
                            <p className="text-[13px] text-faint">That section does not exist.</p>
                        )}
                    </div>
                </div>
            </div>

            <AnimatePresence>
                {dirty && (
                    <motion.div
                        initial={{ opacity: 0, y: 20 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: 20 }}
                        transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                        className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center px-4"
                    >
                        <Glass className="pointer-events-auto flex items-center gap-3 rounded-full py-2 pl-5 pr-2">
                            <span className="text-[13px] text-dim">Unsaved changes</span>
                            <Button variant="ghost" size="sm" onClick={discard}>
                                <RotateCcw size={13} /> Discard
                            </Button>
                            <Button variant="primary" size="sm" onClick={save} loading={saving}>
                                <Save size={13} /> Save
                            </Button>
                        </Glass>
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
}
