// central config: everything comes from env (set by the python transport)
module.exports = {
    TOKEN: process.env.DISCORD_TOKEN,
    PORT: parseInt(process.env.PORT || '3030', 10),
    // never 0.0.0.0: the command API can write as Bea and mint invites
    BIND_HOST: process.env.BIND_HOST || '127.0.0.1',
    API_TOKEN: process.env.API_TOKEN || '',
    BRAIN_API_URL: process.env.BRAIN_API_URL || 'http://127.0.0.1:8000',
    ADMIN_ID: process.env.ADMIN_ID || '',
    ACCESS_MODE: process.env.ACCESS_MODE || 'strict',
    DUCK_THRESHOLD_MS: parseInt(process.env.DUCK_THRESHOLD_MS || '400', 10),
    INTERRUPT_THRESHOLD_MS: parseInt(process.env.INTERRUPT_THRESHOLD_MS || '4000', 10),
    // how far into a silence a turn is sent to be transcribed early; 0 is off
    EARLY_STT_MS: parseInt(process.env.EARLY_STT_MS || '0', 10),
};
