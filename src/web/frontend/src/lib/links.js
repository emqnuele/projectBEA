/**
 * Where the project lives, in one place.
 *
 * Three of these were already spelled out in a component each, which is how a
 * moved docs site becomes four dead links instead of one.
 */

export const AUTHOR = 'emqnuele';

export const LINKS = {
    site: 'https://projectbea.emqnuele.dev',
    docs: 'https://projectbea.emqnuele.dev/docs',
    repo: 'https://github.com/emqnuele/projectBEA',
    author: 'https://emanuelefaraci.com',
    // BeaCraft, the Minecraft mod her body runs in: the versions page always
    // leads with the newest jar, so nobody has to know which one is latest
    mod: 'https://modrinth.com/mod/projectbea',
    modLatest: 'https://modrinth.com/mod/projectbea/versions',
};

/**
 * A page of the docs site, from its slug: `skills/minecraft`, or
 * `architecture#attention` for a heading on it. No slug is the docs home.
 */
export function docsPage(slug) {
    return slug ? `${LINKS.docs}/${slug.replace(/^\/+/, '')}` : LINKS.docs;
}

/** What to show for a link: the host and path, without the scheme. */
export function pretty(url) {
    return url.replace(/^https?:\/\//, '').replace(/\/$/, '');
}
