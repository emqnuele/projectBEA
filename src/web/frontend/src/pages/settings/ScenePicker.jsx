import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';
import { api } from '../../api';
import { Button } from '../../components/ui/controls';
import { CheckRow, TextInput } from '../../components/ui/fields';
import { sceneRows, withScene } from '../../lib/director';

/** The scenes OBS has, to tick. Without OBS, the ones already chosen and a box to type a name in. */
export function ScenePicker({ id, value, onChange }) {
    const [obs, setObs] = useState(null);
    const [typed, setTyped] = useState('');
    const chosen = Array.isArray(value) ? value : [];

    const read = useCallback(async (signal) => {
        try {
            setObs(await api.directorScenes(signal));
        } catch (e) {
            if (e.name !== 'AbortError') setObs({ connected: false, scenes: [] });
        }
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        read(controller.signal);
        return () => controller.abort();
    }, [read]);

    const add = () => {
        if (typed.trim()) onChange(withScene(chosen, typed, true));
        setTyped('');
    };

    return (
        <div id={id} role="group" aria-label="Scenes she may use" className="space-y-1.5">
            {chosen.length === 0 && (
                <p className="flex items-start gap-1.5 text-[12px] leading-snug text-dim">
                    <AlertTriangle size={13} className="mt-0.5 shrink-0" style={{ color: 'var(--flux-err)' }} />
                    No scene is chosen, so she cannot change scene. Choose the ones she may put on air.
                </p>
            )}
            {sceneRows(chosen, obs?.scenes).map((row) => (
                <CheckRow
                    key={row.name}
                    checked={row.chosen}
                    onChange={(wanted) => onChange(withScene(chosen, row.name, wanted))}
                    title={row.name}
                    help={row.missing && obs?.connected ? 'OBS has no scene with this name now.' : undefined}
                />
            ))}
            {obs && !obs.connected && (
                <>
                    <div className="flex items-center justify-between gap-3">
                        <p className="text-[11px] leading-snug text-faint">
                            OBS is not connected, so its scenes cannot be listed. Open it and read them again,
                            or type a name exactly as OBS has it.
                        </p>
                        <Button size="sm" variant="outline" onClick={() => read()}>
                            <RotateCcw size={13} /> Read again
                        </Button>
                    </div>
                    <TextInput
                        aria-label="Scene name"
                        value={typed}
                        placeholder="A scene name, then Enter"
                        onChange={(e) => setTyped(e.target.value)}
                        onBlur={add}
                        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }}
                    />
                </>
            )}
        </div>
    );
}
