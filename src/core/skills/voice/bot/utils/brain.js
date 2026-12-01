const http = require('node:http');
const axios = require('axios');
const config = require('../config');

// a proxy from the environment must never see a call to this machine, or its token
const DIRECT = { proxy: false, httpAgent: new http.Agent() };

/**
 * every http call the bot makes to the brain. the brain takes these only from
 * whoever holds the token it minted for this process.
 */
function postToBrain(path, body, headers = {}, base = config.BRAIN_API_URL) {
    return axios.post(`${base}${path}`, body, {
        ...DIRECT,
        // a redirect would carry the token somewhere else
        maxRedirects: 0,
        headers: { ...headers, Authorization: `Bearer ${config.API_TOKEN}` },
    });
}

module.exports = { postToBrain };
