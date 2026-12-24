import React, { useEffect, useRef, useState } from 'react';
import { Bold, Code, Hash, Italic, List } from 'lucide-react';
import { Modal } from '../../components/ui/Modal';
import { Button, IconButton } from '../../components/ui/controls';
import { t } from '../../i18n/index.js';

const TOOLS = [
    { icon: Bold, get label() { return t('settingsPromptEditor.bold'); }, prefix: '**', suffix: '**' },
    { icon: Italic, get label() { return t('settingsPromptEditor.italic'); }, prefix: '*', suffix: '*' },
    { icon: Hash, get label() { return t('settingsPromptEditor.heading'); }, prefix: '## ' },
    { icon: List, get label() { return t('settingsPromptEditor.listItem'); }, prefix: '- ' },
    { icon: Code, get label() { return t('settingsPromptEditor.codeBlock'); }, prefix: '```\n', suffix: '\n```' },
];

export function PromptEditor({ open, value, onClose, onSave }) {
    const [text, setText] = useState(value);
    const areaRef = useRef(null);

    useEffect(() => { if (open) setText(value); }, [open, value]);

    const wrap = ({ prefix, suffix = '' }) => {
        const area = areaRef.current;
        if (!area) return;
        const { selectionStart: start, selectionEnd: end, value: content } = area;
        const next = content.slice(0, start) + prefix + content.slice(start, end) + suffix + content.slice(end);
        setText(next);
        requestAnimationFrame(() => {
            area.focus();
            area.setSelectionRange(start + prefix.length, end + prefix.length);
        });
    };

    return (
        <Modal
            open={open}
            onClose={onClose}
            size="xl"
            title={t('settingsPromptEditor.instructions')}
            description={t('settingsPromptEditor.markdownCharactersApplied', { count: text.length })}
            footer={
                <>
                    <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
                    <Button variant="primary" onClick={() => onSave(text)}>{t('settingsPromptEditor.useTheseInstructions')}</Button>
                </>
            }
        >
            <div className="-mx-5 -my-4 flex h-[62vh] flex-col">
                <div className="flex items-center gap-0.5 border-b border-line px-3 py-1.5">
                    {TOOLS.map((tool) => (
                        <IconButton key={tool.label} label={tool.label} size="sm" onClick={() => wrap(tool)}>
                            <tool.icon size={13} />
                        </IconButton>
                    ))}
                </div>
                <textarea
                    ref={areaRef}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    spellCheck="false"
                    aria-label={t('settingsPromptEditor.instructions')}
                    placeholder={t('settingsPromptEditor.leaveEmptyToUseThe')}
                    className="bare min-h-0 flex-1 resize-none bg-transparent p-5 font-mono text-[12.5px]
                               leading-relaxed text-text outline-none placeholder:text-faint"
                />
            </div>
        </Modal>
    );
}
