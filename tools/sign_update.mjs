import { createHash, sign, verify } from 'node:crypto';
import { createReadStream, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const [, , folder, tag] = process.argv;
if (!/^v\d+\.\d+\.\d+$/.test(tag)) throw Error('Expected stable desktop tag');
const key = process.env.DESKTOP_UPDATE_SIGNING_KEY;
if (!key) throw Error('Configure DESKTOP_UPDATE_SIGNING_KEY before publishing');
const prefix = 'StrongholdAssistant-Desktop-win-x86_64-';
const assets = [];
for (const name of readdirSync(folder).sort()) {
    if (name !== 'desktop-index.json') {
        if (!name.startsWith(prefix) || !name.endsWith(tag + '.zip')) continue;
        const base = name.slice(prefix.length, -(tag.length + 4));
        if (base && !/^v\d+\.\d+\.\d+-to-$/.test(base)) continue;
    }
    const path = join(folder, name);
    const size = statSync(path).size;
    if (!size || size > 1024 ** 3) throw Error('Unsupported package size');
    const hash = createHash('sha256');
    for await (const chunk of createReadStream(path)) hash.update(chunk);
    assets.push({name, size, digest: 'sha256:' + hash.digest('hex'),
        browser_download_url: 'https://github.com/CookieEatingChampion/StrongholdAssistant/releases/download/' + tag + '/' + name});
}
if (!assets.some(a => a.name === prefix + tag + '.zip')) throw Error('Missing full package');
const payload = Buffer.from(JSON.stringify({schema: 1, tag_name: tag, assets}));
const signature = sign('sha256', payload, key);
const publicKey = readFileSync(new URL('../desktop/update-public.pem', import.meta.url));
if (!verify('sha256', payload, publicKey, signature)) throw Error('Signing key mismatch');
writeFileSync(join(folder, 'latest.json'), JSON.stringify({
    payload: payload.toString('base64'), signature: signature.toString('base64')
}));
