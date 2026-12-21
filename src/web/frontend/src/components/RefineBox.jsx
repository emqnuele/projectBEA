import React, { useState } from 'react';
import { Sparkles } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { useToast } from '../state/ToastProvider';
import { Button } from './ui/controls';
import { TextInput } from './ui/fields';

/** Says what to change in a character in plain words; the caller decides whether to keep it. */
export function RefineBox({ soul, name, onChange, className }) {
    const [instruction, setInstruction] = useState('');
    const [busy, setBusy] = useState(false);
    const toast = useToast();
    const ready = Boolean(instruction.trim() && soul?.trim());

    const refine = async () => {
        if (!ready || busy) return;
        setBusy(true);
        try {
            const result = await api.refinePersona({ soul, instruction, name });
            onChange(result.soul);
            setInstruction('');
        } catch (e) {
            toast.error('Nothing changed', e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className={cn('flex items-center gap-2', className)}>
            <TextInput
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') refine(); }}
                placeholder="Say what to change: “less polite, and she swears”"
                aria-label="What to change"
            />
            <Button variant="outline" size="sm" onClick={refine} loading={busy} disabled={!ready}>
                <Sparkles size={13} /> Change it
            </Button>
        </div>
    );
}
