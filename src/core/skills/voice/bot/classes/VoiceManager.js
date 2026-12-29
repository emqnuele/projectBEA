const {
    joinVoiceChannel,
    getVoiceConnection,
    VoiceConnectionStatus,
    VoiceConnectionDisconnectReason,
    entersState,
    EndBehaviorType,
    createAudioPlayer,
    createAudioResource,
    StreamType,
    AudioPlayerStatus
} = require('@discordjs/voice');
const prism = require('prism-media');
const { postToBrain } = require('../utils/brain');
const FormData = require('form-data');
const { PassThrough, pipeline } = require('stream');
const config = require('../config');
const whitelist = require('../whitelist');
const { BrainLink } = require('./BrainLink');
const { PcmGain } = require('./PcmGain');
const { createSpeechBuffer } = require('./SpeechBuffer');
const { pcmToWav, BYTES_PER_MS } = require('./Pcm');

// discord encrypts voice end to end now (dave): without it the bot joins the
// channel but stays deaf and mute on channels that enforce it. @discordjs/voice
// 0.19 negotiates dave through @snazzah/davey, so this stays explicit rather
// than relying on a library default.
function buildJoinOptions(guildId, channelId, adapterCreator) {
    return {
        channelId: channelId,
        guildId: guildId,
        adapterCreator: adapterCreator,
        selfDeaf: false,
        selfMute: false,
        daveEncryption: true,
    };
}

// discord closes a receive stream this long after a client stops transmitting.
// It is kept short on purpose: what a turn is now gets decided by the hangover
// in SpeechBuffer, so there is no reason to hold a subscription open waiting.
const STREAM_END_MS = 200;

// how often a turn that has gone quiet is checked for being over: once a frame,
// so the end of a turn is noticed within twenty milliseconds of the hangover
// rather than up to a hundred after it. A sweep is a loop over the people in
// the call, and costs nothing at this rate.
const TICK_MS = 20;

// the fade-down while someone talks over her, the fade-back-up once they stop,
// and what she stops at. 0.25 is audible but gone quickly, and 200ms is short
// enough to feel immediate on both ramps
const DUCK_GAIN = 0.25;
// in a group somebody is always talking over her: turned down that far for each
// of them she would never be heard at all
const CROWD = 3;
const CROWD_DUCK_GAIN = 0.7;
// how much longer it takes to stop her in a group, or when she cut in on purpose
const HOLDS_HER_GROUND = 2;
const DUCK_RAMP_MS = 250;
const UNDUCK_RAMP_MS = 200;
const STOP_RAMP_MS = 200;

// how long a dropped connection gets to find its way back before it is
// declared dead. The official @discordjs/voice pattern: a transient blip
// moves the connection to Signalling/Connecting on its own, and only a
// connection still stuck in Disconnected after this is destroyed.
const DISCONNECT_TIMEOUT_MS = 5000;

// how long a pause mid-line still counts as her speaking; the utterance itself only ends on the brain's last frame
const MAX_GAP_MS = 3000;

// a sentence written whole passes the gain whole, so no fade or duck could reach it
const FRAME_BYTES = 20 * BYTES_PER_MS;

// measured 60-80ms between the gain and the room; a stop waits it out or cuts the fade short
const FADE_LAG_MS = 80;

// how much of a line the bot may hold ahead of the player before it is the
// brain's pacing that is wrong rather than the bot's buffer. The bot cannot
// pause a socket it does not own, so this is observed and said out loud
// instead of being waited on
const MAX_QUEUED_MS = 5000;

// the player pads a line the brain has not fed for up to MAX_GAP_MS with
// silence, and the room hears that silence. She is only speaking while a
// packet has actually been played recently: a hole in her voice is not her
// talking, and counting it as her made somebody speaking over the hole read
// as talking over her
const STARVED_MS = 150;

function playerOptions(gapMs = MAX_GAP_MS) {
    return { behaviors: { maxMissedFrames: Math.ceil(gapMs / 20) } };
}

// something said over her that never took the floor is something she
// overheard, and overhearing must not start the clock on an answer
function routeOf(turn) {
    return turn.overheard && !turn.interrupted ? '/voice/transcript' : '/discord/audio';
}

// makes two pieces of one speaker in the same millisecond distinct
let pieceCount = 0;

class VoiceManager {
    constructor(client) {
        this.client = client;
        this.connections = new Map(); // guildId -> connection data
        this.apiBaseUrl = config.BRAIN_API_URL;
        // the owner may want her writing only; the brain says so as soon as it connects
        this.callsAllowed = true;
        this.behave({});

        // two stages of being talked over: turn down, then stop
        this.DUCK_THRESHOLD_MS = config.DUCK_THRESHOLD_MS;
        this.INTERRUPT_THRESHOLD_MS = config.INTERRUPT_THRESHOLD_MS;
        this.EARLY_STT_MS = config.EARLY_STT_MS;

        // everyone currently leaning on her. She comes back up when it empties,
        // not when the first of them stops — in a call with three people the
        // other two are still talking
        this.ducking = new Set();

        // her voice arrives here, whenever she decides to speak
        this.link = new BrainLink(this);
        this.link.start();

        // people coming and going changes how she should read the room, and
        // being dragged elsewhere changes where she is
        client.on('voiceStateUpdate', (oldState, newState) =>
            this.handleVoiceStateUpdate(oldState, newState));
    }

    // she is in at most one call at a time
    currentGuild() {
        return [...this.connections.keys()][0] || null;
    }

    // leave every voice channel we're connected to (the discord_leave_voice tool)
    leaveAll() {
        for (const guildId of [...this.connections.keys()]) {
            this.handleLeave(guildId);
        }
    }

    async handleJoin(guildId, channelId, adapterCreator) {
        if (!this.callsAllowed) return false;
        try {
            const connection = joinVoiceChannel(
                buildJoinOptions(guildId, channelId, adapterCreator));

            const player = createAudioPlayer(playerOptions());
            connection.subscribe(player);

            const connectionData = {
                connection,
                player,
                channelId,
                isSpeaking: false, // true when bea is actively playing audio
                speech: null,      // the utterance currently on the wire
                heardMs: 0,        // the player's count, for noticing a starved line
                playedAt: 0,       // when a packet last reached the room
                subscriptions: new Map(), // userid -> opusstream
                speakers: new Map(),      // userid -> the turn they are taking
                tick: null,               // the sweep that notices one ending
            };

            this.connections.set(guildId, connectionData);
            this.watchPlayer(guildId, player, connectionData);

            // every state is logged, not just ready and disconnected: a handshake
            // that never completes looks exactly like a working call otherwise
            connection.on(VoiceConnectionStatus.Signalling, () => {
                console.log(`[VoiceManager] Signalling in guild ${guildId}`);
            });

            connection.on(VoiceConnectionStatus.Connecting, () => {
                console.log(`[VoiceManager] Connecting in guild ${guildId}`);
            });

            connection.on(VoiceConnectionStatus.Ready, () => {
                console.log(`[VoiceManager] Connection ready in guild ${guildId}`);
                this.listenToUsers(guildId);
                this.announceCall();
            });

            // a network blip moves the connection to Signalling/Connecting on
            // its own; only a connection still stuck here afterwards is dead.
            // Destroying it matters: without the destroy Discord keeps her in
            // the call while the brain thinks she left — sitting there deaf.
            connection.on(VoiceConnectionStatus.Disconnected, () => {
                console.log(`[VoiceManager] Disconnected from guild ${guildId}`);
                this.handleDisconnect(guildId).catch((err) => {
                    console.error(`[VoiceManager] Disconnect handling failed:`, err.message);
                });
            });

            connection.on(VoiceConnectionStatus.Destroyed, () => {
                console.log(`[VoiceManager] Connection destroyed in guild ${guildId}`);
                this.cleanup(guildId);
            });

            return true;
        } catch (error) {
            console.error(`[VoiceManager] Error joining:`, error);
            return false;
        }
    }

    watchPlayer(guildId, player, connectionData) {
        player.on(AudioPlayerStatus.Playing, () => {
            connectionData.isSpeaking = true;
            connectionData.playedAt = Date.now();
            console.log('[VoiceManager] Bea: SPEAKING');
        });
        player.on(AudioPlayerStatus.Idle, () => {
            connectionData.isSpeaking = false;
            const speech = connectionData.speech;
            if (speech && !speech.ended) {
                // ran dry mid-line: reporting it done made the brain drop the rest
                console.log('[VoiceManager] Bea: WAITING for the rest of her line');
                return;
            }
            console.log('[VoiceManager] Bea: IDLE');
            this.finishUtterance(guildId, 'done');
        });
        player.on(AudioPlayerStatus.Paused, () => {
            connectionData.isSpeaking = false;
            console.log('[VoiceManager] Bea: PAUSED');
        });
    }

    handleLeave(guildId) {
        const data = this.connections.get(guildId);
        if (data && data.connection) {
            data.connection.destroy();
        }
        this.cleanup(guildId);
    }

    // a dropped voice connection: wait out the transient, destroy the dead.
    // `entersState` is injected so the tests can answer without a real call.
    async handleDisconnect(guildId, waitFor = entersState) {
        const data = this.connections.get(guildId);
        if (!data) return;
        const connection = data.connection;

        const state = connection.state || {};
        // kicked (4014) or had the endpoint pulled: reconnecting is futile
        if (state.reason === VoiceConnectionDisconnectReason.WebSocketClose
            && state.closeCode === 4014) {
            console.log(`[VoiceManager] Kicked from guild ${guildId}; destroying.`);
            try { connection.destroy(); } catch (e) { /* already gone */ }
            this.cleanup(guildId);
            return;
        }
        // asked for it ourselves via handleLeave: the destroy is already done
        if (state.reason === VoiceConnectionDisconnectReason.Manual) {
            this.cleanup(guildId);
            return;
        }

        try {
            await Promise.race([
                waitFor(connection, VoiceConnectionStatus.Signalling, DISCONNECT_TIMEOUT_MS),
                waitFor(connection, VoiceConnectionStatus.Connecting, DISCONNECT_TIMEOUT_MS),
            ]);
            console.log(`[VoiceManager] Reconnecting in guild ${guildId}; keeping the call.`);
            this.announceCall();
        } catch (e) {
            console.log(`[VoiceManager] Connection in guild ${guildId} stayed down; destroying.`);
            try { connection.destroy(); } catch (err) { /* already gone */ }
            this.cleanup(guildId);
        }
    }

    // the bot is the authority on where she is only when the brain is told:
    // a drag to another channel must move her state, a kick must end it.
    // Anything anyone else does only changes how many people are in the room.
    handleVoiceStateUpdate(oldState, newState) {
        try {
            const botId = this.client && this.client.user ? this.client.user.id : null;
            const memberId = (newState && newState.member && newState.member.id)
                || (oldState && oldState.member && oldState.member.id);
            if (botId && memberId && memberId !== botId) {
                this.announceCall();
                return;
            }

            const guildId = (newState && newState.guild && newState.guild.id)
                || (oldState && oldState.guild && oldState.guild.id);
            const newChannel = (newState && newState.channelId) || null;
            const data = guildId ? this.connections.get(guildId) : null;

            if (!newChannel) {
                // kicked, or disconnected from the outside: the voice connection
                // object is dead either way, so destroy it rather than leaving
                // Discord thinking she is still in the call
                if (data && data.connection) {
                    try { data.connection.destroy(); } catch (e) { /* already gone */ }
                }
                if (guildId) this.cleanup(guildId);
                else this.announceCall();
                return;
            }

            if (data && newChannel !== data.channelId) {
                console.log(`[VoiceManager] Moved in guild ${guildId}: ${data.channelId} -> ${newChannel}`);
                data.channelId = newChannel;
            }
            this.announceCall();
        } catch (e) {
            console.error('[VoiceManager] voiceStateUpdate failed:', e.message);
        }
    }

    cleanup(guildId) {
        const data = this.connections.get(guildId);
        if (data) {
            this.finishUtterance(guildId, 'stopped');
            if (data.player) data.player.stop();
            if (data.tick) clearInterval(data.tick);
            for (const stream of data.subscriptions.values()) {
                stream.destroy();
            }
            // whatever anybody was halfway through saying was said to a call
            // that no longer exists
            for (const speaker of data.speakers.values()) {
                this.dropPieces(speaker);
                speaker.buffer.abandon();
            }
            data.speakers.clear();
            this.ducking.clear();
            this.connections.delete(guildId);
        }
        this.announceCall();
    }

    listenToUsers(guildId) {
        const data = this.connections.get(guildId);
        if (!data) return;

        const receiver = data.connection.receiver;
        // Ready fires again on a reconnect with a NEW receiver: the tick guard
        // below must not leave the new one without a listener, or she goes
        // deaf while still sitting in the call
        if (data.tick && data.receiver === receiver) return;
        data.receiver = receiver;

        // discord opens a stream per burst of transmission, not per sentence,
        // so this fires again every time somebody takes a breath. What it opens
        // is a subscription; the turn it belongs to is decided elsewhere.
        receiver.speaking.on('start', (userId) => {
            if (data.subscriptions.has(userId)) return;
            this.createStream(guildId, userId);
        });

        if (!data.tick) data.tick = setInterval(() => this.sweep(guildId), TICK_MS);
    }

    /** The turn of somebody who is talking, or about to be. */
    speakerFor(data, userId) {
        let speaker = data.speakers.get(userId);
        if (!speaker) {
            speaker = {
                buffer: createSpeechBuffer({
                    duckMs: this.DUCK_THRESHOLD_MS,
                    interruptMs: this.INTERRUPT_THRESHOLD_MS,
                    earlyMs: this.EARLY_STT_MS,
                }),
                // the turn going out in pieces: the last one's id, and whether
                // the brain has been told more follows it
                pieces: null,
                // whether the brain knows this run of talking is more than a noise
                voiced: false,
            };
            data.speakers.set(userId, speaker);
        }
        return speaker;
    }

    /**
     * Nothing arrived from anyone this tick, or not from everyone. A turn ends
     * on a silence, and a silence is the absence of packets — so it can only be
     * noticed by looking, never by being told.
     */
    sweep(guildId) {
        const data = this.connections.get(guildId);
        if (!data) return;
        const now = Date.now();
        const beaSpeaking = this.audible(data, now);
        const patience = this.patienceOf(guildId, data);
        for (const [userId, speaker] of data.speakers) {
            this.act(guildId, userId, speaker.buffer.gap(now, { beaSpeaking, patience }));
            this.sendEarly(guildId, userId, speaker, now);
        }
    }

    /** Her manners, as the brain has them set: they can change in the middle of a call. */
    behave({ group_size: groupSize, finish_lines: finishLines, cut_in_after_ms: cutInAfterMs }) {
        this.groupSize = groupSize || CROWD;
        this.finishLines = finishLines || 'group';
        this.cutInAfterMs = cutInAfterMs || 0;
    }

    crowded(guildId) {
        return this.listenerCount(guildId) >= this.groupSize;
    }

    // whether nobody talking over her stops the line she is saying
    finishesHerLine(guildId) {
        return this.finishLines === 'always' || (this.finishLines === 'group' && this.crowded(guildId));
    }

    // how much longer than usual she goes on under somebody talking over her
    patienceOf(guildId, data) {
        const over = Boolean(data.speech && data.speech.over);
        return over || this.crowded(guildId) ? HOLDS_HER_GROUND : 1;
    }

    // whether sound of hers is actually reaching the room. The player keeps a
    // starved line in the Playing state while it pads it with silence, so the
    // timestamp of the last packet it took is what tells a voice from a hole
    audible(data, now) {
        const speech = data.speech;
        if (!data.isSpeaking || !speech) return false;
        const heard = this.heardOf(speech);
        if (heard > (data.heardMs || 0)) {
            data.heardMs = heard;
            data.playedAt = now;
        }
        return data.playedAt > 0 && now - data.playedAt <= STARVED_MS;
    }

    createStream(guildId, userId) {
        const data = this.connections.get(guildId);
        if (!data) return;

        const opusStream = data.connection.receiver.subscribe(userId, {
            end: { behavior: EndBehaviorType.AfterSilence, duration: STREAM_END_MS },
        });
        data.subscriptions.set(userId, opusStream);

        // decode opus to pcm (signed 16-bit little endian, 48khz, stereo)
        const decoder = new prism.opus.Decoder({ frameSize: 960, channels: 2, rate: 48000 });
        const pcmStream = opusStream.pipe(decoder);
        const speaker = this.speakerFor(data, userId);

        pcmStream.on('data', (chunk) => {
            // read her speaking state per chunk rather than once when the stream
            // opened: she can start or stop in the middle of somebody's sentence
            const now = Date.now();
            const opened = speaker.buffer.open;
            const report = speaker.buffer.push(chunk, {
                now,
                beaSpeaking: this.audible(data, now),
                patience: this.patienceOf(guildId, data),
            });
            // told the moment it is believed, not when the turn is over: the
            // turn reaches the brain seconds later, and by then she may already
            // be answering the half of the sentence that came before it
            if (!opened && speaker.buffer.open) {
                this.hearing(userId, 'start');
                speaker.voiced = false;
            }
            // and again once it cannot be a cough: there will be words to answer
            if (!speaker.voiced && speaker.buffer.certain) {
                speaker.voiced = true;
                this.hearing(userId, 'voiced');
            }
            // they went on after a piece went out: it was a breath, not the end
            const resumed = speaker.buffer.resumed({ cutInMs: this.cutInAfterMs });
            if (resumed) this.morePieces(speaker, resumed);
            this.act(guildId, userId, report);
        });

        opusStream.on('error', (err) => {
            // `pipe` does not forward errors, so a stream that dies mid-burst
            // without this would take the whole process down
            console.error(`[VoiceManager] Receive stream error for ${userId}:`, err.message);
            close();
        });
        const close = () => {
            if (data.subscriptions.get(userId) === opusStream) data.subscriptions.delete(userId);
        };
        pcmStream.on('end', close);
        pcmStream.on('error', (err) => {
            console.error(`[VoiceManager] Stream error for ${userId}:`, err.message);
            close();
        });
    }

    /** What the call does about one answer from somebody's turn. */
    act(guildId, userId, report) {
        if (report.duck) {
            this.ducking.add(userId);
            const data = this.connections.get(guildId);
            // she is the one talking over them: turning herself down for it is no way to cut in
            if (!(data && data.speech && data.speech.over)) {
                console.log('[VoiceManager] Someone is talking over her — ducking');
                this.duck(this.crowded(guildId) ? CROWD_DUCK_GAIN : DUCK_GAIN, DUCK_RAMP_MS);
            }
        }

        // where she finishes what she is saying they are not ignored: the turn is
        // marked as said to her, and she answers it when she is done
        if (report.interrupt && !this.finishesHerLine(guildId)) {
            console.log('[VoiceManager] Sustained speech — interrupting her');
            this.stopSpeaking(STOP_RAMP_MS);
            this.tellBrain('/interrupt');
        }

        if (report.released) {
            this.ducking.delete(userId);
            // only once the last of them has stopped: coming back up while
            // somebody else is still going would just duck her again
            if (this.ducking.size === 0) this.duck(1, UNDUCK_RAMP_MS);
        }

        // nothing above this is awaited, and an unhandled rejection here would
        // take the whole bot down over one turn that could not be delivered
        if (report.ended) {
            this.sendTurn(guildId, userId).catch((e) => {
                console.error('[VoiceManager] Could not deliver a turn:', e.message);
            });
        }
    }

    /** A turn that is over: transcribe it, or throw it away as room noise. */
    async sendTurn(guildId, userId) {
        const data = this.connections.get(guildId);
        const speaker = data && data.speakers.get(userId);
        if (!speaker) return;

        const turn = speaker.buffer.take();
        const pieces = speaker.pieces;
        speaker.pieces = null;
        // the turn already went out in pieces: what is left is to say it is over
        if (pieces && turn && turn.pieces && routeOf(turn) === pieces.route) {
            if (turn.covered) {
                this.settlePiece(pieces.last, 'end');
                if (!speaker.buffer.open) this.hearing(userId, 'end');
                console.log(`[VoiceManager] ${userId}: ${turn.voicedMs}ms of speech, sent in pieces`);
                return;
            }
            if (!pieces.told) this.settlePiece(pieces.last, 'more');
            this.hearing(userId, 'sent');
            if (!speaker.buffer.open) this.hearing(userId, 'end');
            await this.upload(guildId, userId, { ...turn.rest, overheard: turn.overheard,
                interrupted: turn.interrupted }, { follows: pieces.last });
            return;
        }
        // whatever was sent in pieces is not this turn after all: it goes whole
        if (pieces) this.settlePiece(pieces.last, 'drop');

        // before anything is awaited: the brain must know a turn is on its way
        // before it can possibly have arrived
        if (turn) this.hearing(userId, 'sent');
        // a turn cut for length leaves them still talking
        if (!speaker.buffer.open) this.hearing(userId, 'end');
        if (!turn) {
            console.log(`[VoiceManager] Nothing said by ${userId} — dropping the noise`);
            return;
        }
        await this.upload(guildId, userId, turn);
    }

    /**
     * What was said since the last silence, sent while the hangover still
     * judges whether this one is the end. The brain transcribes each piece at
     * once and joins them when it is told the turn is over; the decision of
     * when a turn ends does not move.
     */
    sendEarly(guildId, userId, speaker, now) {
        const piece = speaker.buffer.early(now);
        if (!piece) return;
        pieceCount += 1;
        const id = `${userId}-${now}-${pieceCount}`;
        const follows = speaker.pieces ? speaker.pieces.last : null;
        const route = speaker.pieces ? speaker.pieces.route : routeOf(piece);
        speaker.pieces = { last: id, route, told: false, before: speaker.pieces };
        this.hearing(userId, 'sent');
        this.upload(guildId, userId, piece, { earlyId: id, follows }).catch((e) => {
            console.error('[VoiceManager] Could not send a piece of a turn:', e.message);
        });
    }

    /**
     * They went on: the last piece is not the end of the turn. After a pause too
     * short to cut at (`again`) it is not a piece at all, and its audio is in the next.
     */
    morePieces(speaker, how) {
        const { pieces } = speaker;
        if (!pieces || pieces.told) return;
        this.settlePiece(pieces.last, how);
        if (how === 'again') {
            speaker.pieces = pieces.before;
            return;
        }
        pieces.told = true;
        // only an `again` ever looks back, and this piece can no longer have one
        pieces.before = null;
    }

    /** The turn going out in pieces will never be finished. */
    dropPieces(speaker) {
        if (!speaker.pieces) return;
        const { last } = speaker.pieces;
        speaker.pieces = null;
        this.settlePiece(last, 'drop');
    }

    settlePiece(id, verdict) {
        postToBrain('/voice/early', { id, verdict }, {}, this.apiBaseUrl).catch((e) => {
            console.error('[VoiceManager] /voice/early failed:', e.message);
        });
    }

    async upload(guildId, userId, turn, { earlyId = null, follows = null } = {}) {
        const username = await this.displayNameOf(guildId, userId);
        const wav = pcmToWav(turn.pcm);
        const route = routeOf(turn);
        console.log(`[VoiceManager] ${username}: ${turn.voicedMs}ms of speech -> ${route}`
            + `${earlyId ? ' (a piece)' : ''}${follows ? ' (the rest)' : ''}`);

        try {
            const form = this.speechForm(wav, guildId, userId, username);
            // how long ago they stopped: the brain's stopwatch starts there, not at the upload
            if (turn.lastVoiceAt) form.append('ended_ms_ago', String(Math.max(0, Date.now() - turn.lastVoiceAt)));
            if (earlyId) form.append('early_id', earlyId);
            if (follows) form.append('follows', follows);
            await postToBrain(route, form, form.getHeaders(), this.apiBaseUrl);
        } catch (error) {
            console.error(`[VoiceManager] ${route} failed:`, error.message);
        }
    }

    /**
     * Somebody talking, as it happens: `start` when they are believed, `voiced`
     * once they have said enough to be sent as a turn, `sent`
     * when a turn of theirs leaves to be transcribed, `end` when they stop.
     * Best effort over the push channel: a brain that misses one only waits
     * less, and it times the state out on its own.
     */
    hearing(userId, state) {
        this.link.send({ type: 'hearing', state, user_id: String(userId) });
    }

    // the brain is on the other end of a socket that can be down; a turn that
    // cannot be delivered is lost, and that must not take the call with it
    tellBrain(path) {
        postToBrain(path, undefined, {}, this.apiBaseUrl).catch((e) => {
            console.error(`[VoiceManager] ${path} failed:`, e.message);
        });
    }

    // what the brain needs to weigh a voice perception: who said it, whether it
    // knows them, and how many people are in the room with her
    speechForm(wavBuffer, guildId, userId, username) {
        const form = new FormData();
        form.append('file', wavBuffer, { filename: 'audio.wav', contentType: 'audio/wav' });
        form.append('username', username);
        form.append('user_id', userId);
        form.append('whitelisted', String(whitelist.has(userId)));
        form.append('listeners', String(this.listenerCount(guildId)));
        return form;
    }

    // everyone in the call but her
    membersOf(guildId) {
        const data = this.connections.get(guildId);
        const channelId = data && data.channelId;
        if (!channelId) return [];
        try {
            const channel = this.client.channels.cache.get(channelId);
            if (!channel || !channel.members) return [];
            return [...channel.members.values()].filter((m) => m.id !== this.client.user.id);
        } catch (e) {
            return [];
        }
    }

    // humans in the call, Bea excluded: at one, everything said is said to her
    listenerCount(guildId) {
        return this.membersOf(guildId).length;
    }

    async displayNameOf(guildId, userId) {
        try {
            const guild = await this.client.guilds.fetch(guildId);
            const member = await guild.members.fetch(userId);
            return member.displayName;
        } catch (e) {
            console.error("Error fetching user:", e);
            return userId;
        }
    }

    // --- her voice, pushed from the brain ----------------------------------

    // tells the brain where she is and how many people are in there with her.
    // the brain never assumes: being dragged into a call is as real as joining one
    announceCall() {
        const guildId = this.currentGuild();
        const data = guildId ? this.connections.get(guildId) : null;
        if (!data) {
            this.link.send({ type: 'left' });
            return;
        }
        this.link.send({
            type: 'joined',
            channel_id: data.channelId,
            listeners: this.listenerCount(guildId),
            people: this.membersOf(guildId).map((m) => ({
                id: String(m.id), name: String(m.displayName || (m.user && m.user.username) || ''),
            })),
        });
    }

    /**
     * one chunk of an utterance. the first chunk starts the playback, so sound
     * begins before the rest has even been synthesised.
     */
    playPushed(header, pcm) {
        const guildId = this.currentGuild();
        const data = guildId ? this.connections.get(guildId) : null;
        if (!data || !data.player) return;

        let speech = data.speech;
        if (!speech || speech.id !== header.utterance_id) {
            speech = this.openUtterance(guildId, header.utterance_id, Boolean(header.over));
        } else if (pcm && pcm.length && !speech.ended && !this.canTakeMore(data, speech)) {
            this.resumeUtterance(data, speech);
        }
        if (pcm && pcm.length) {
            speech.writtenMs += pcm.length / BYTES_PER_MS;
            for (let at = 0; at < pcm.length; at += FRAME_BYTES) {
                // the return value is the player pushing back. Ignoring it is
                // fine — the bytes are buffered, never lost — but a line held
                // seconds ahead of the room is a pacing bug worth naming
                if (!speech.source.write(pcm.subarray(at, at + FRAME_BYTES))) {
                    speech.pushedBack = true;
                }
            }
            this.warnIfQueuedAhead(speech);
        }
        if (header.last) this.endUtterance(guildId, data, speech);
    }

    endUtterance(guildId, data, speech) {
        speech.ended = true;
        speech.source.end();
        // already ran dry: no player will go idle to report it
        if (data.player.state.status === AudioPlayerStatus.Idle) this.finishUtterance(guildId, 'done');
    }

    openUtterance(guildId, utteranceId, over = false) {
        const data = this.connections.get(guildId);
        this.finishUtterance(guildId, 'stopped');

        data.speech = { id: utteranceId, over, ended: false, playedBefore: 0, writtenMs: 0, resumed: 0 };
        // the player's count starts over for the new line, so the starved
        // tracker must too or it would keep reading the old line's count.
        // playedAt too, or the new line reads as speaking before its first
        // packet for up to STARVED_MS after the old line
        data.heardMs = 0;
        data.playedAt = 0;
        this.startStream(data, data.speech);
        this.report(utteranceId, 0, 'playing');
        return data.speech;
    }

    // a stream the player gave up on cannot be played again
    resumeUtterance(data, speech) {
        const before = speech.gain;
        const abandoned = { source: speech.source, resource: speech.resource };
        // marked before the player switches resources: the destroy that
        // follows would otherwise reach the error log as a failure
        if (abandoned.source) abandoned.source.superseded = true;
        speech.playedBefore = this.heardOf(speech);
        speech.resumed += 1;
        this.startStream(data, speech);
        speech.gain.continueFrom(before);
        this.dispose(abandoned);
    }

    // tears down the streams of a line the player has moved off of.
    // `superseded` keeps the teardown out of the error log: a pipeline that
    // closes because it was replaced is not a pipeline that failed
    dispose(streams) {
        if (!streams.source) return;
        streams.source.superseded = true;
        streams.source.destroy();
        if (streams.resource) streams.resource.playStream.destroy();
    }

    startStream(data, speech) {
        const source = new PassThrough();
        const gain = new PcmGain(
            () => this.report(speech.id, this.heardOf(speech), 'playing', speech.resumed));
        // our own encoder, so a third of a second is not queued between a fade and the room
        const encoder = new prism.opus.Encoder({
            rate: 48000, channels: 2, frameSize: 960,
            readableHighWaterMark: 1, writableHighWaterMark: FRAME_BYTES,
        });
        pipeline(source, gain, encoder, (error) => {
            // the callback is the only place an encoder or stream error lands,
            // and swallowing it hid a dead encoder behind a line that closed
            // as if the room had heard it. The player destroys the encoder on
            // purpose when it moves to another resource or stops, and that
            // closes the pipeline as "premature"; anything else is a failure
            if (!error || source.superseded) return;
            if (error.code === 'ERR_STREAM_PREMATURE_CLOSE') return;
            console.error(`[VoiceManager] audio pipeline failed: ${error.message}`);
        });

        const resource = createAudioResource(encoder, { inputType: StreamType.Opus });
        Object.assign(speech, { source, gain, resource });
        data.player.play(resource);
    }

    // a line the bot is holding seconds ahead of the room: the brain pushes a
    // piece at a time, so this means it is sending faster than playback
    warnIfQueuedAhead(speech) {
        if (!speech.pushedBack || speech.warnedAhead) return;
        const ahead = Math.round(speech.writtenMs - this.heardOf(speech));
        if (ahead <= MAX_QUEUED_MS) return;
        speech.warnedAhead = true;
        console.warn(`[VoiceManager] ${ahead}ms of ${speech.id} is queued ahead of the room`);
    }

    // the player's count, the only one not ahead of the room
    heardOf(speech) {
        return speech.playedBefore + (speech.resource ? speech.resource.playbackDuration : 0);
    }

    canTakeMore(data, speech) {
        const { resource } = speech;
        return data.player.state.resource === resource && !resource.ended
            && resource.silenceRemaining === -1;
    }

    finishUtterance(guildId, state) {
        const data = this.connections.get(guildId);
        if (!data || !data.speech) return;
        const speech = data.speech;
        data.speech = null;
        speech.source.end();
        this.report(speech.id, this.heardOf(speech), state, speech.resumed);
    }

    /** fades her out and stops. the ramp is the difference between trailing off
     *  and being cut mid-word, and the report says how much the room actually got. */
    stopSpeaking(rampMs = STOP_RAMP_MS) {
        const guildId = this.currentGuild();
        const data = guildId ? this.connections.get(guildId) : null;
        if (!data || !data.speech) return;

        const speech = data.speech;
        speech.gain.rampTo(0, rampMs);
        for (const { buffer } of data.speakers.values()) if (buffer.open) buffer.addressed();
        // a new utterance can start inside the fade and must not be the one
        // this times out. It finishes only the utterance it faded, and only if
        // that utterance is still the one on the wire.
        setTimeout(() => {
            const still = this.connections.get(guildId);
            if (!still || still.speech !== speech) return;
            this.finishUtterance(guildId, 'stopped');
            still.player.stop();
        }, rampMs + FADE_LAG_MS);
    }

    /** turns her down without stopping her: someone said "sì sì", not "no aspetta" */
    duck(gain, rampMs = 250) {
        const guildId = this.currentGuild();
        const data = guildId ? this.connections.get(guildId) : null;
        if (!data || !data.speech) return;
        data.speech.gain.rampTo(gain, rampMs);
    }

    /** stops accepting more of this utterance; what is already queued plays out */
    cancelPending() {
        const guildId = this.currentGuild();
        const data = guildId ? this.connections.get(guildId) : null;
        if (data && data.speech) this.endUtterance(guildId, data, data.speech);
    }

    report(utteranceId, playedMs, state, resumed = 0) {
        this.link.send({
            type: 'playback', utterance_id: utteranceId, played_ms: playedMs, state, resumed,
        });
    }
}

module.exports = VoiceManager;
module.exports.buildJoinOptions = buildJoinOptions;
module.exports.DISCONNECT_TIMEOUT_MS = DISCONNECT_TIMEOUT_MS;
module.exports.playerOptions = playerOptions;
