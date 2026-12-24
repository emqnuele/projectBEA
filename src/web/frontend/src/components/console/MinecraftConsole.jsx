import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
    ArrowDown, ArrowUp, Box, Eye, Hammer, Heart, MapPin, MessageSquare, Swords,
    Trash2, Utensils, X,
} from 'lucide-react';
import { openSocket } from '../../api';
import { cn } from '../../lib/cn';
import { MotionGlass } from '../glass/Glass';
import { Button, IconButton } from '../ui/controls';
import { Badge } from '../ui/feedback';
import { locale, t } from '../../i18n/index.js';

const DIRECTIONS = [['north', 'N'], ['south', 'S'], ['east', 'E'], ['west', 'W']];
const EQUIP_SLOTS = ['mainhand', 'offhand', 'armor'];

const INITIAL_INPUTS = {
    chat: '', findBlock: '', findRadius: 50, findPillar: false, findBridge: false,
    craftItem: '', craftQty: 1, blockName: '', equipItem: '', equipDest: 'mainhand',
    attackTarget: '', discardItem: '', mineDepth: 3, bridgeCount: 5, bridgeDir: 'north',
    pillarHeight: 3, smeltInput: '', smeltFuel: '', storeName: '',
};

/**
 * Direct control of her body on the server.
 *
 * A debugging cockpit, not something the stream sees: it talks to the mod over
 * the same WebSocket she uses, so anything typed here is a command she did not
 * choose to give.
 */
export default function MinecraftConsole({ serverUrl, onClose }) {
    const [status, setStatus] = useState('connecting');
    const [data, setData] = useState({
        player: null, inventory: null, lidar: { blocks: [] }, entities: [], screenshot: null,
    });
    const [logs, setLogs] = useState([]);
    const [inputs, setInputs] = useState(INITIAL_INPUTS);
    const [moveTo, setMoveTo] = useState({ x: '', y: '', z: '' });
    const [target, setTarget] = useState({ x: '', y: '', z: '' });

    const socketRef = useRef(null);
    const retryRef = useRef(null);
    // the reconnect timer has to call the very function being defined
    const connectRef = useRef(() => { });

    const log = useCallback((source, text) => {
        setLogs((prev) => [`[${new Date().toLocaleTimeString(locale())}] ${source}: ${text}`, ...prev].slice(0, 120));
    }, []);

    const connect = useCallback(() => {
        if (socketRef.current) return;
        setStatus('connecting');
        try {
            // relayed by the server: the page may be on another machine than the game
            const socket = openSocket('/minecraft/console');
            socketRef.current = socket;

            socket.onopen = () => { setStatus('connected'); log('system', t('minecraftConsole.connectedToTheMod')); };
            socket.onclose = () => {
                setStatus('disconnected');
                socketRef.current = null;
                retryRef.current = setTimeout(() => connectRef.current(), 3000);
            };
            socket.onerror = () => setStatus('error');
            socket.onmessage = (event) => {
                try {
                    const message = JSON.parse(event.data);
                    if (message.player) {
                        setData((prev) => ({
                            ...prev,
                            player: message.player,
                            inventory: message.inventory ?? prev.inventory,
                            lidar: message.lidar || prev.lidar,
                            entities: message.entities || prev.entities,
                        }));
                    } else if (message.type === 'screenshot') {
                        setData((prev) => ({ ...prev, screenshot: message.data }));
                    } else if (message.status) {
                        log(message.status, [message.result, message.message].filter(Boolean).join(' — ') || 'ok');
                    }
                } catch {
                    log('error', t('minecraftConsole.theModSentSomethingThat'));
                }
            };
        } catch {
            setStatus('error');
        }
    }, [log]);

    useEffect(() => { connectRef.current = connect; }, [connect]);

    useEffect(() => {
        connect();
        return () => {
            socketRef.current?.close();
            if (retryRef.current) clearTimeout(retryRef.current);
        };
    }, [connect]);

    useEffect(() => {
        const onKey = (event) => { if (event.key === 'Escape') onClose(); };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose]);

    const send = (action, parameters = {}) => {
        const socket = socketRef.current;
        if (!socket || socket.readyState !== WebSocket.OPEN) {
            log('error', t('minecraftConsole.notConnectedNothingWasSent'));
            return;
        }
        socket.send(JSON.stringify({ action, parameters }));
        log('sent', action);
    };

    const setInput = (key, value) => setInputs((prev) => ({ ...prev, [key]: value }));
    const number = (value) => (value === '' ? undefined : parseFloat(value));

    const craftable = [
        ...(data.inventory?.context?.craftable_2x2 || []),
        ...(data.inventory?.context?.craftable_3x3 || []),
    ].filter((item, index, all) => all.findIndex((other) => other.item === item.item) === index);

    return (
        <div className="fixed inset-0 z-[120] flex items-center justify-center bg-black/60 p-3 backdrop-blur-[3px]">
            {/* the pane fades itself, so its frost is there from the first frame */}
            <MotionGlass
                initial={{ opacity: 0, scale: 0.985 }}
                animate={{ opacity: 1, scale: 1 }}
                role="dialog"
                aria-modal="true"
                aria-label={t('minecraftConsole.minecraftConsole')}
                material="thick"
                className="flex h-full w-full max-w-[1500px] flex-col overflow-hidden rounded-b4"
            >
                    <header className="flex shrink-0 items-center gap-3 border-b border-line px-4 py-3">
                        <Box size={16} style={{ color: 'var(--flux-act)' }} />
                        <h2 className="font-display text-sm font-semibold text-text">{t('minecraftConsole.herBody')}</h2>
                        <Badge
                            dot
                            color={status === 'connected' ? 'var(--flux-act)' : 'var(--flux-err)'}
                        >
                            {status}
                        </Badge>
                        <span className="hidden truncate font-mono text-[10px] text-faint sm:block">{serverUrl}</span>
                        <IconButton label={t('minecraftConsole.closeTheConsole')} onClick={onClose} className="ml-auto">
                            <X size={16} />
                        </IconButton>
                    </header>

                    <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
                        {/* --- commands --- */}
                        <div className="w-full shrink-0 space-y-4 overflow-y-auto border-line p-3 lg:w-80 lg:border-r">
                            <Panel title={t('minecraftConsole.move')}>
                                <div className="flex gap-1.5">
                                    <Coord value={moveTo.x} onChange={(v) => setMoveTo({ ...moveTo, x: v })} label="X" />
                                    <Coord value={moveTo.y} onChange={(v) => setMoveTo({ ...moveTo, y: v })} label="Y" />
                                    <Coord value={moveTo.z} onChange={(v) => setMoveTo({ ...moveTo, z: v })} label="Z" />
                                    <Button
                                        size="sm"
                                        variant="primary"
                                        onClick={() => send('move_to', {
                                            x: number(moveTo.x), y: number(moveTo.y), z: number(moveTo.z),
                                        })}
                                    >
                                        {t('minecraftConsole.go')}
                                    </Button>
                                </div>
                                <div className="grid grid-cols-4 gap-1.5">
                                    {DIRECTIONS.map(([value, label]) => (
                                        <Button key={value} size="sm" variant="outline" onClick={() => send('look_at', { direction: value })}>
                                            {label}
                                        </Button>
                                    ))}
                                </div>
                                <Button size="sm" variant="danger" className="w-full" onClick={() => send('stop_moving')}>
                                    {t('minecraftConsole.stopEverything')}
                                </Button>
                            </Panel>

                            <Panel title={t('minecraftConsole.target')} hint={t('minecraftConsole.theBlockTheActionsBelow')}>
                                <div className="flex gap-1.5">
                                    <Coord value={target.x} onChange={(v) => setTarget({ ...target, x: v })} label="X" />
                                    <Coord value={target.y} onChange={(v) => setTarget({ ...target, y: v })} label="Y" />
                                    <Coord value={target.z} onChange={(v) => setTarget({ ...target, z: v })} label="Z" />
                                </div>
                                <Text value={inputs.blockName} onChange={(v) => setInput('blockName', v)} placeholder={t('minecraftConsole.blockNameEGDirt')} />
                                <div className="grid grid-cols-3 gap-1.5">
                                    <Button size="sm" variant="outline" onClick={() => send('mine_block', {
                                        x: number(target.x), y: number(target.y), z: number(target.z),
                                    })}>
                                        <Hammer size={12} /> {t('minecraftConsole.mine')}
                                    </Button>
                                    <Button size="sm" variant="outline" onClick={() => send('place_block', {
                                        x: number(target.x), y: number(target.y), z: number(target.z), block: inputs.blockName,
                                    })}>
                                        <Box size={12} /> {t('minecraftConsole.place')}
                                    </Button>
                                    <Button size="sm" variant="outline" onClick={() => send('use_block', {
                                        x: number(target.x), y: number(target.y), z: number(target.z),
                                    })}>
                                        {t('common.use')}
                                    </Button>
                                </div>
                            </Panel>

                            <Panel title={t('minecraftConsole.find')}>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.findBlock} onChange={(v) => setInput('findBlock', v)} placeholder={t('minecraftConsole.wood')} />
                                    <Coord value={inputs.findRadius} onChange={(v) => setInput('findRadius', v)} label="R" />
                                    <Button size="sm" variant="primary" onClick={() => send('find_block', {
                                        block: inputs.findBlock,
                                        radius: parseInt(inputs.findRadius, 10) || 50,
                                        allowPillaring: inputs.findPillar,
                                        allowBridging: inputs.findBridge,
                                    })}>
                                        {t('minecraftConsole.find')}
                                    </Button>
                                </div>
                                <div className="flex gap-4">
                                    <Check checked={inputs.findPillar} onChange={(v) => setInput('findPillar', v)} label={t('minecraftConsole.mayPillar')} />
                                    <Check checked={inputs.findBridge} onChange={(v) => setInput('findBridge', v)} label={t('minecraftConsole.mayBridge')} />
                                </div>
                            </Panel>

                            <Panel title={t('minecraftConsole.terrain')}>
                                <div className="flex gap-1.5">
                                    <Coord value={inputs.pillarHeight} onChange={(v) => setInput('pillarHeight', v)} label="H" />
                                    <Button size="sm" variant="outline" className="flex-1" onClick={() => send('pillar_up', {
                                        height: parseInt(inputs.pillarHeight, 10) || 1, block: inputs.blockName,
                                    })}>
                                        <ArrowUp size={12} /> {t('minecraftConsole.pillarUp')}
                                    </Button>
                                </div>
                                <div className="flex gap-1.5">
                                    <Coord value={inputs.mineDepth} onChange={(v) => setInput('mineDepth', v)} label="D" />
                                    <Button size="sm" variant="outline" className="flex-1" onClick={() => send('mine_down', {
                                        depth: parseInt(inputs.mineDepth, 10) || 1,
                                    })}>
                                        <ArrowDown size={12} /> {t('minecraftConsole.mineDown')}
                                    </Button>
                                </div>
                                <div className="flex gap-1.5">
                                    <Coord value={inputs.bridgeCount} onChange={(v) => setInput('bridgeCount', v)} label="#" />
                                    <select
                                        value={inputs.bridgeDir}
                                        onChange={(e) => setInput('bridgeDir', e.target.value)}
                                        aria-label={t('minecraftConsole.bridgeDirection')}
                                        className="rounded-b1 border border-line bg-fill px-1.5 text-[11px] text-text outline-none"
                                    >
                                        {DIRECTIONS.map(([value, label]) => (
                                            <option key={value} value={value}>{label}</option>
                                        ))}
                                    </select>
                                    <Button size="sm" variant="outline" className="flex-1" onClick={() => send('bridge', {
                                        count: parseInt(inputs.bridgeCount, 10) || 1, direction: inputs.bridgeDir,
                                    })}>
                                        {t('minecraftConsole.bridge')}
                                    </Button>
                                </div>
                                <Button size="sm" variant="outline" className="w-full" onClick={() => send('bridge', {
                                    x: number(target.x), z: number(target.z),
                                })}>
                                    {t('minecraftConsole.bridgeToTheTarget')}
                                </Button>
                            </Panel>

                            <Panel title={t('minecraftConsole.craft')} hint={t('minecraftConsole.recipesSheCanMakeRight', { count: craftable.length })}>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.craftItem} onChange={(v) => setInput('craftItem', v)} placeholder={t('minecraftConsole.stick')} />
                                    <Coord value={inputs.craftQty} onChange={(v) => setInput('craftQty', v)} label={t('minecraftConsole.qty')} />
                                    <Button size="sm" variant="primary" onClick={() => send('craft_item', {
                                        item: inputs.craftItem, quantity: parseInt(inputs.craftQty, 10) || 1,
                                    })}>
                                        {t('minecraftConsole.craft')}
                                    </Button>
                                </div>
                                {craftable.length > 0 && (
                                    <div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto">
                                        {craftable.slice(0, 18).map((recipe) => (
                                            <button
                                                key={recipe.item}
                                                onClick={() => { setInput('craftItem', recipe.item.replace('minecraft:', '')); setInput('craftQty', 1); }}
                                                title={t('minecraftConsole.upTo', { max_craftable: recipe.max_craftable })}
                                                className="max-w-[8rem] truncate rounded border border-line px-1.5 py-0.5 font-mono text-[9px] text-dim transition-colors hover:border-line-strong hover:text-text"
                                            >
                                                {recipe.item.replace('minecraft:', '')}
                                            </button>
                                        ))}
                                    </div>
                                )}
                            </Panel>

                            <Panel title={t('minecraftConsole.containers')}>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.smeltInput} onChange={(v) => setInput('smeltInput', v)} placeholder={t('minecraftConsole.input')} />
                                    <Text value={inputs.smeltFuel} onChange={(v) => setInput('smeltFuel', v)} placeholder={t('minecraftConsole.fuel')} />
                                    <Button size="sm" variant="outline" onClick={() => send('smelt_item', {
                                        input_item: inputs.smeltInput, fuel_item: inputs.smeltFuel,
                                    })}>
                                        {t('minecraftConsole.smelt')}
                                    </Button>
                                </div>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.storeName} onChange={(v) => setInput('storeName', v)} placeholder={t('minecraftConsole.item')} />
                                    <Button size="sm" variant="outline" onClick={() => send('store_item', { item: inputs.storeName })}>{t('minecraftConsole.store')}</Button>
                                    <Button size="sm" variant="outline" onClick={() => send('retrieve_item', { item: inputs.storeName })}>{t('minecraftConsole.take')}</Button>
                                </div>
                            </Panel>

                            <Panel title={t('minecraftConsole.inventory')}>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.equipItem} onChange={(v) => setInput('equipItem', v)} placeholder={t('minecraftConsole.itemToEquip')} />
                                    <select
                                        value={inputs.equipDest}
                                        onChange={(e) => setInput('equipDest', e.target.value)}
                                        aria-label={t('minecraftConsole.whereToEquipIt')}
                                        className="rounded-b1 border border-line bg-fill px-1.5 text-[11px] text-text outline-none"
                                    >
                                        {EQUIP_SLOTS.map((slot) => (
                                            <option key={slot} value={slot}>{t(`minecraftConsole.slots.${slot}`)}</option>
                                        ))}
                                    </select>
                                    <Button size="sm" variant="outline" onClick={() => send('equip_item', {
                                        item: inputs.equipItem, destination: inputs.equipDest,
                                    })}>
                                        {t('minecraftConsole.equip')}
                                    </Button>
                                </div>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.discardItem} onChange={(v) => setInput('discardItem', v)} placeholder={t('minecraftConsole.itemToThrowAway')} />
                                    <IconButton label={t('minecraftConsole.throwItAway')} size="sm" variant="danger" onClick={() => send('discard_item', { item: inputs.discardItem })}>
                                        <Trash2 size={12} />
                                    </IconButton>
                                    <IconButton label={t('minecraftConsole.eatSomething')} size="sm" variant="outline" onClick={() => send('eat_food', {})}>
                                        <Utensils size={12} />
                                    </IconButton>
                                </div>
                            </Panel>

                            <Panel title={t('minecraftConsole.fight')}>
                                <div className="flex gap-1.5">
                                    <Text value={inputs.attackTarget} onChange={(v) => setInput('attackTarget', v)} placeholder={t('minecraftConsole.entityIdOrName')} />
                                    <Button size="sm" variant="danger" onClick={() => {
                                        const raw = inputs.attackTarget;
                                        const parsed = Number.parseInt(raw, 10);
                                        send('attack_entity', { target: Number.isNaN(parsed) ? raw : parsed });
                                    }}>
                                        <Swords size={12} /> {t('minecraftConsole.attack')}
                                    </Button>
                                </div>
                            </Panel>

                            <Panel title={t('minecraftConsole.saySomething')}>
                                <div className="flex gap-1.5">
                                    <Text
                                        value={inputs.chat}
                                        onChange={(v) => setInput('chat', v)}
                                        placeholder={t('minecraftConsole.intoTheGameChat')}
                                        onEnter={() => { send('chat', { message: inputs.chat }); setInput('chat', ''); }}
                                    />
                                    <IconButton label={t('minecraftConsole.sendToGameChat')} size="sm" variant="primary" onClick={() => {
                                        send('chat', { message: inputs.chat });
                                        setInput('chat', '');
                                    }}>
                                        <MessageSquare size={13} />
                                    </IconButton>
                                </div>
                            </Panel>
                        </div>

                        {/* --- what she can see --- */}
                        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                            <div className="flex min-h-0 flex-1 flex-col border-b border-line lg:flex-row">
                                <div className="flex min-h-0 flex-1 flex-col p-3">
                                    <div className="mb-2 flex items-center justify-between">
                                        <h3 className="font-display text-[12px] font-semibold text-text">{t('minecraftConsole.whatSheSees')}</h3>
                                        <Button size="sm" variant="outline" onClick={() => send('request_screenshot')}>
                                            <Eye size={12} /> {t('minecraftConsole.refresh')}
                                        </Button>
                                    </div>
                                    <div className="grid min-h-0 flex-1 place-items-center overflow-hidden rounded-b2 border border-line bg-sunk">
                                        {data.screenshot ? (
                                            <img
                                                alt={t('minecraftConsole.herCurrentViewOfThe')}
                                                src={`data:image/png;base64,${data.screenshot}`}
                                                className="h-full w-full object-contain"
                                            />
                                        ) : (
                                            <span className="font-mono text-[11px] text-faint">{t('minecraftConsole.noImageYet')}</span>
                                        )}
                                    </div>
                                </div>

                                <div className="flex min-h-0 flex-col p-3 lg:w-[22rem]">
                                    <h3 className="mb-2 font-display text-[12px] font-semibold text-text">{t('minecraftConsole.log')}</h3>
                                    <div className="min-h-0 flex-1 overflow-y-auto rounded-b2 border border-line bg-sunk p-2">
                                        {logs.length === 0 ? (
                                            <p className="py-4 text-center font-mono text-[11px] text-faint">{t('minecraftConsole.nothingYet')}</p>
                                        ) : logs.map((line, index) => (
                                            <p key={index} className="break-words border-b border-line py-0.5 font-mono text-[10.5px] text-dim last:border-0">
                                                {line}
                                            </p>
                                        ))}
                                    </div>
                                </div>
                            </div>

                            <div className="flex min-h-0 flex-1 flex-col gap-3 p-3 lg:flex-row">
                                <div className="flex min-h-0 flex-col gap-3 lg:w-60">
                                    <div className="space-y-2 rounded-b2 border border-line bg-fill p-3">
                                        <Stat
                                            icon={MapPin}
                                            label={t('minecraftConsole.position')}
                                            value={data.player
                                                ? `${data.player.position.x.toFixed(1)}, ${data.player.position.y.toFixed(1)}, ${data.player.position.z.toFixed(1)}`
                                                : 'unknown'}
                                        />
                                        <Stat
                                            icon={Heart}
                                            label={t('minecraftConsole.health')}
                                            value={`${data.player?.health?.toFixed(0) ?? 0} / 20`}
                                            color="var(--flux-err)"
                                        />
                                        <Stat
                                            icon={Utensils}
                                            label={t('minecraftConsole.food')}
                                            value={`${data.player?.food ?? 0} / 20`}
                                            color="var(--vital)"
                                        />
                                    </div>

                                    <div className="min-h-0 flex-1 overflow-y-auto rounded-b2 border border-line bg-fill p-2">
                                        <p className="sticky top-0 bg-transparent pb-1 font-mono text-[9px] uppercase tracking-wider text-faint">
                                            {t('minecraftConsole.aroundHerClickToTarget')}
                                        </p>
                                        {data.lidar.blocks.slice(0, 60).map((block, index) => (
                                            <button
                                                key={`${block.x}-${block.y}-${block.z}-${index}`}
                                                onClick={() => {
                                                    setMoveTo({ x: block.x, y: block.y + 1, z: block.z });
                                                    setTarget({ x: block.x, y: block.y, z: block.z });
                                                }}
                                                className="block w-full truncate rounded px-1 text-left font-mono text-[10px] text-faint transition-colors hover:bg-fill-2 hover:text-text"
                                            >
                                                [{block.x},{block.y},{block.z}] {block.name.replace('minecraft:', '')}
                                            </button>
                                        ))}
                                    </div>
                                </div>

                                <div className="flex min-h-0 flex-1 flex-col gap-3">
                                    <div className="rounded-b2 border border-line bg-fill p-3">
                                        <p className="mb-2 font-mono text-[9px] uppercase tracking-wider text-faint">{t('minecraftConsole.hotbar')}</p>
                                        <div className="flex flex-wrap justify-center gap-1">
                                            {data.inventory?.hotbar?.map((slot, index) => (
                                                <Slot
                                                    key={slot?.slot ?? `hotbar-${index}`}
                                                    slot={slot}
                                                    selected={slot && slot.slot === data.inventory.selected_slot}
                                                    onClick={() => slot && send('select_slot', { slot: slot.slot })}
                                                />
                                            ))}
                                        </div>
                                    </div>
                                    <div className="min-h-0 flex-1 overflow-y-auto rounded-b2 border border-line bg-fill p-3">
                                        <p className="mb-2 font-mono text-[9px] uppercase tracking-wider text-faint">{t('minecraftConsole.inventory')}</p>
                                        <div className="mx-auto grid w-fit grid-cols-9 gap-1">
                                            {data.inventory?.main?.map((slot, index) => (
                                                <Slot key={slot?.slot ?? `main-${index}`} slot={slot} />
                                            ))}
                                        </div>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>
            </MotionGlass>
        </div>
    );
}

function Panel({ title, hint, children }) {
    return (
        <section className="space-y-2">
            <div className="flex items-baseline gap-2">
                <h3 className="font-mono text-[9px] font-bold uppercase tracking-wider text-faint">{title}</h3>
                {hint && <span className="truncate text-[10px] text-faint">{hint}</span>}
            </div>
            {children}
        </section>
    );
}

const FIELD =
    'min-w-0 rounded-b1 border border-line bg-fill px-2 py-1 text-[11px] text-text ' +
    'outline-none transition-colors placeholder:text-faint';

function Coord({ value, onChange, label }) {
    return (
        <input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder={label}
            aria-label={label}
            className={cn(FIELD, 'w-12 text-center font-mono')}
        />
    );
}

function Text({ value, onChange, placeholder, onEnter }) {
    return (
        <input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && onEnter) onEnter(); }}
            placeholder={placeholder}
            aria-label={placeholder}
            className={cn(FIELD, 'flex-1')}
        />
    );
}

function Check({ checked, onChange, label }) {
    return (
        <label className="flex cursor-pointer items-center gap-1.5 text-[10px] text-dim">
            <input
                type="checkbox"
                checked={checked}
                onChange={(e) => onChange(e.target.checked)}
                className="h-3 w-3 accent-[color:var(--vital)]"
            />
            {label}
        </label>
    );
}

function Stat({ icon: Icon, label, value, color }) {
    return (
        <div className="flex items-center gap-2">
            <Icon size={12} className="shrink-0 text-faint" />
            <span className="text-[11px] text-faint">{label}</span>
            <span className="ml-auto truncate font-mono text-[11px]" style={{ color: color || 'var(--text)' }}>
                {value}
            </span>
        </div>
    );
}

function Slot({ slot, selected, onClick }) {
    if (!slot) {
        return <span className="h-9 w-9 rounded-b1 border border-line bg-sunk" />;
    }
    return (
        <button
            onClick={onClick}
            title={slot.item}
            className={cn(
                'relative grid h-9 w-9 place-items-center rounded-b1 border transition-colors',
                selected ? 'border-transparent' : 'border-line bg-sunk hover:border-line-strong',
            )}
            style={selected ? {
                background: 'var(--vital-soft)',
                boxShadow: 'inset 0 0 0 1px color-mix(in srgb, var(--vital) 55%, transparent)',
            } : undefined}
        >
            {slot.count > 0 && (
                <>
                    <span className="px-0.5 text-center font-mono text-[8px] leading-tight text-dim">
                        {slot.item?.replace('minecraft:', '').slice(0, 4)}
                    </span>
                    <span className="absolute -bottom-1 -right-1 rounded-full border border-line bg-bg px-1 font-mono text-[8px] text-text">
                        {slot.count}
                    </span>
                </>
            )}
        </button>
    );
}
