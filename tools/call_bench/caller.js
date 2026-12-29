/**
 * The bot's half of a call with nobody from discord in it, for `bench.py`.
 *
 * The real VoiceManager, the real detector, the real player and the real
 * socket to the brain. The only thing stood in for is the person: their voice
 * is a turn out of the `vad_bench` corpus, through opus at discord's bitrate,
 * one packet every twenty milliseconds on a clock that does not drift.
 *
 * It is driven over stdin, one json line per command, and says what happened
 * over stdout, one json line per event, each stamped with the wall clock:
 *
 *     -> {"cmd": "play", "turn": 3}      say turn 3 of the scenario
 *     -> {"cmd": "quit"}
 *     <- {"e": "speech_end", "turn": 3, "t": 1794258178927.4}
 *     <- {"e": "playing", "id": "...", "t": ...}   her first packet leaves for the room
 *     <- {"e": "voice", "id": "...", "after_ms": n}   and this far into the line there is a voice
 */

const fs = require('fs');
const path = require('path');
const readline = require('readline');
const { createRequire } = require('module');
const { PassThrough } = require('stream');
const { performance } = require('perf_hooks');

const ROOT = path.resolve(__dirname, '..', '..');
const BOT = path.join(ROOT, 'src/core/skills/voice/bot');
const botRequire = createRequire(path.join(BOT, 'package.json'));

const { createAudioPlayer, AudioPlayerStatus } = botRequire('@discordjs/voice');
const { OpusEncoder } = botRequire('@discordjs/opus');
const VoiceManager = require(path.join(BOT, 'classes/VoiceManager'));

const FRAME_MS = 20;
const FRAME_BYTES = 3840;
const BYTES_PER_S = 192000;
const BITRATE = 64000;
// below this a packet of hers is silence to whoever is listening, about -42 dBFS
const QUIET = 260;
// how much of the room before a turn is played in front of it
const LEAD_S = 0.3;
// how long discord's own gate keeps sending after the voice stops (assumed, as in vad_bench)
const GATE_RELEASE_MS = 300;

function option(name, fallback) {
    const at = process.argv.indexOf(`--${name}`);
    return at > 0 ? process.argv[at + 1] : fallback;
}

const corpus = option('corpus', path.join(ROOT, 'data/vad_bench'));
const scenario = option('scenario', 'clean');
const gated = option('mic', 'open') === 'gated';

const meta = JSON.parse(fs.readFileSync(path.join(corpus, `${scenario}.json`), 'utf8'));
const pcm = fs.readFileSync(path.join(corpus, `${scenario}.pcm`));

const now = () => performance.timeOrigin + performance.now();
const say = (event) => process.stdout.write(`${JSON.stringify({ ...event, t: now() })}\n`);

/** The frames of the corpus between two moments, whole frames only. */
function frames(fromS, toS) {
    const out = [];
    const first = Math.max(0, Math.floor((fromS * BYTES_PER_S) / FRAME_BYTES));
    const last = Math.min(Math.floor(pcm.length / FRAME_BYTES), Math.ceil((toS * BYTES_PER_S) / FRAME_BYTES));
    for (let n = first; n < last; n += 1) out.push(pcm.subarray(n * FRAME_BYTES, (n + 1) * FRAME_BYTES));
    return out;
}

// the room with nobody talking in it: what the scenario sounds like before its first turn
const bed = frames(0.2, Math.max(0.4, meta.turns.length ? meta.turns[0].start - 0.2 : 1.0));

// --- the call ------------------------------------------------------------------

const client = {
    user: { id: 'bot' },
    channels: { cache: new Map([['call', { members: new Map([['bot', { id: 'bot' }], ['u', { id: 'u' }]]) }]]) },
    guilds: { fetch: async () => { throw new Error('no discord here'); } },
    on() {},
};
const player = createAudioPlayer({
    behaviors: { ...VoiceManager.playerOptions().behaviors, noSubscriber: 'play' },
});
const packets = new PassThrough({ objectMode: true });
const data = {
    player, channelId: 'call', isSpeaking: false, speech: null, heardMs: 0, playedAt: 0,
    subscriptions: new Map(), speakers: new Map(), tick: null,
    connection: { receiver: { subscribe: () => packets } },
};

const announce = VoiceManager.prototype.announceCall;
let listening = false;
VoiceManager.prototype.announceCall = function () {
    if (!this.connections.has('g')) {
        this.connections.set('g', data);
        this.watchPlayer('g', player, data);
    }
    if (!listening && this.link.open) {
        listening = true;
        this.createStream('g', 'u');
        data.tick = setInterval(() => this.sweep('g'), FRAME_MS);
        say({ e: 'ready', turns: meta.turns.length });
    }
    return announce.call(this);
};
VoiceManager.prototype.displayNameOf = async () => 'ema';

// what the room and the brain are told, as it happens
const hearing = VoiceManager.prototype.hearing;
VoiceManager.prototype.hearing = function (userId, state, ...rest) {
    say({ e: 'hearing', state });
    return hearing.call(this, userId, state, ...rest);
};
const open = VoiceManager.prototype.openUtterance;
VoiceManager.prototype.openUtterance = function (guildId, id) {
    say({ e: 'first_frame', id });
    return open.call(this, guildId, id);
};
// a line can open with silence, and nobody hears her until it is over
let quiet = null;
const push = VoiceManager.prototype.playPushed;
VoiceManager.prototype.playPushed = function (header, pcm, ...rest) {
    if (header && header.utterance_id && (!quiet || quiet.id !== header.utterance_id)) {
        quiet = { id: header.utterance_id, ms: 0, over: false };
    }
    for (let at = 0; pcm && !quiet.over && at + 1920 <= pcm.length; at += 1920) {
        let energy = 0;
        for (let i = at; i < at + 1920; i += 2) energy += pcm.readInt16LE(i) ** 2;
        if (Math.sqrt(energy / 960) > QUIET) {
            quiet.over = true;
            say({ e: 'voice', id: quiet.id, after_ms: quiet.ms });
        }
        quiet.ms += 10;
    }
    return push.call(this, header, pcm, ...rest);
};
const report = VoiceManager.prototype.report;
VoiceManager.prototype.report = function (id, playedMs, state, resumed) {
    if (state !== 'playing') say({ e: 'finished', id, state, played_ms: Math.round(playedMs) });
    return report.call(this, id, playedMs, state, resumed);
};
const duck = VoiceManager.prototype.duck;
VoiceManager.prototype.duck = function (gain, rampMs) {
    if (gain < 1) say({ e: 'duck' });
    return duck.call(this, gain, rampMs);
};
const tell = VoiceManager.prototype.tellBrain;
VoiceManager.prototype.tellBrain = function (route) {
    if (route === '/interrupt') say({ e: 'interrupt' });
    return tell.call(this, route);
};
player.on(AudioPlayerStatus.Playing, () => say({ e: 'playing', id: data.speech ? data.speech.id : null }));

const manager = new VoiceManager(client);

// --- the person ----------------------------------------------------------------

const encoder = new OpusEncoder(48000, 2);
encoder.setBitrate(BITRATE);

// what is left of the turn being said, and what to say about each frame of it
let queue = [];
let bedAt = 0;
let quietSince = 0;

function play(index) {
    const turn = meta.turns[index];
    if (!turn) {
        say({ e: 'error', error: `no turn ${index} in ${scenario}` });
        return;
    }
    const from = Math.max(0, turn.start - LEAD_S);
    const audio = frames(from, turn.end + FRAME_MS / 1000);
    const startFrame = Math.floor((turn.start - from) * 1000 / FRAME_MS);
    queue = audio.map((frame, n) => ({
        frame,
        event: n === startFrame ? { e: 'speech_start', turn: index }
            : n === audio.length - 1 ? { e: 'speech_end', turn: index, pause_s: turn.longest_pause } : null,
    }));
}

const started = performance.now();
let sent = 0;
function tick() {
    // as many frames as the clock says are due: a late timer catches up instead of slowing her down
    const due = Math.floor((performance.now() - started) / FRAME_MS);
    while (sent < due) {
        sent += 1;
        const next = queue.shift();
        if (next) {
            quietSince = 0;
            packets.write(encoder.encode(next.frame));
            if (next.event) say(next.event);
        } else {
            quietSince += FRAME_MS;
            // a gated microphone stops sending once its own detector lets go
            if (gated && quietSince > GATE_RELEASE_MS) continue;
            packets.write(encoder.encode(bed[bedAt]));
            bedAt = (bedAt + 1) % bed.length;
        }
    }
    setTimeout(tick, Math.max(1, started + (sent + 1) * FRAME_MS - performance.now()));
}
tick();

readline.createInterface({ input: process.stdin }).on('line', (line) => {
    let command;
    try {
        command = JSON.parse(line);
    } catch (e) {
        return;
    }
    if (command.cmd === 'play') play(command.turn);
    else if (command.cmd === 'quit') {
        manager.link.stop();
        process.exit(0);
    }
});
process.stdin.on('end', () => process.exit(0));
process.on('SIGTERM', () => process.exit(0));
