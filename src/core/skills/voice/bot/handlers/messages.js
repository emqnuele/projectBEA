const { postToBrain } = require('../utils/brain');
const { Events } = require('discord.js');
const { createErrorEmbed } = require('../utils/embed');
const config = require('../config');
const whitelist = require('../whitelist');
const { readable, snippet } = require('../utils/quote');
const { pictures } = require('../utils/pictures');
const { mayReach, normalizeMode, checkCommandAccess } = require('../access');

// single messageCreate handler: routes `!commands` and forwards plain chat to
// the brain as a perception (Bea answers autonomously via her discord tools).
function register(client) {
    client.on(Events.MessageCreate, async (message) => {
        if (message.author.bot) return;

        if (message.content.startsWith('!')) {
            return handleCommand(client, message);
        }
        return handleChat(client, message);
    });
}

async function handleCommand(client, message) {
    const args = message.content.slice(1).trim().split(/ +/);
    const commandName = args.shift().toLowerCase();
    const command = client.commands.get(commandName);
    if (!command) return;

    const userId = message.author.id;
    const isOwner = config.ADMIN_ID !== '' && userId === config.ADMIN_ID;

    // the owner is the admin and runs everything; everyone else needs the
    // whitelist for ordinary commands. A denial always answers: a silent
    // return left people locked out with no way to tell why.
    const access = checkCommandAccess({
        category: command.category,
        isOwner,
        whitelisted: whitelist.has(userId),
    });
    if (!access.allowed) {
        if (access.reason === 'owner-only') {
            await message.reply({ embeds: [createErrorEmbed('That command answers to the owner and nobody else.')] });
        } else {
            await message.reply({ embeds: [createErrorEmbed(
                `You are not on the whitelist (your id: \`${userId}\`). ` +
                `Ask the owner to run \`!wl add ${userId}\`.`
            )] });
        }
        return;
    }

    try {
        await command.execute(message, args, {
            client,
            whitelist: whitelist.list,
            saveWhitelist: whitelist.save,
            isOwner,
            voiceManager: client.voiceManager,
        });
    } catch (error) {
        console.error(error);
        await message.reply({ embeds: [createErrorEmbed('There was an error executing that command!')] });
    }
}

async function handleChat(client, message) {
    const userId = message.author.id;
    const whitelisted = whitelist.has(userId);
    // strict keeps the old wall; boost/open let strangers reach her and let the
    // roster decide over time who becomes someone she knows
    if (!mayReach(normalizeMode(config.ACCESS_MODE), whitelisted)) return;

    const isMentioned = message.mentions.has(client.user.id);
    const isDM = !message.guild;

    let isReplyToBot = false;
    let quotedAuthor = '';
    let quotedText = '';
    if (message.reference && message.reference.messageId) {
        try {
            const replied = await message.channel.messages.fetch(message.reference.messageId);
            isReplyToBot = replied.author.id === client.user.id;
            quotedAuthor = replied.member?.displayName
                || replied.author.globalName || replied.author.username;
            quotedText = snippet(readable(replied));
        } catch (e) {
            console.error('Failed to fetch replied message', e);
        }
    }

    // everything else goes too: whether a line says her name is decided by the
    // engine, which knows what she is called even after a rename
    // said to someone else: then it is no answer to something she said
    const toSomeoneElse = !isMentioned && !isReplyToBot && (
        Boolean(message.reference?.messageId)
        || message.mentions.users.some((user) => user.id !== userId));

    // a picture is something said too: she gets it to look at, and a line
    // that says it is there for a model that cannot see
    const images = pictures(message);
    const said = readable(message, client.user.id);
    const label = images.length === 1 ? '[image]' : images.length ? `[${images.length} images]` : '';
    const cleanContent = [label, said].filter(Boolean).join(' ');
    if (!cleanContent) return;

    const displayName = message.member
        ? message.member.displayName
        : (message.author.globalName || message.author.username);

    // deposit a perception and return: Bea decides whether/how to answer and
    // calls discord_reply / discord_send_message herself (no synchronous reply)
    try {
        await postToBrain('/discord/chat', {
            username: displayName,
            message: cleanContent,
            channelId: message.channel.id,
            userId: userId,
            messageId: message.id,
            isDm: isDM,
            whitelisted,
            mentioned: isMentioned,
            replyToBot: isReplyToBot,
            toSomeoneElse,
            quotedAuthor,
            quotedText,
            images,
        });
    } catch (error) {
        console.error('Error talking to Brain:', error.message);
    }
}

module.exports = { register, handleCommand };
