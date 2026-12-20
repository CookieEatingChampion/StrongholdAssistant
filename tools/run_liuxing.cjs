// Read-only recognition probe for a local 流形终端 installation. No model files are bundled.
// node tools/run_liuxing.cjs <screenshot> [...]  (requires puppeteer-core and Edge)
// --fixtures <v2.0.14 app/assets> runs all samples. --fixtures-keep-frame
// repeats the 1280-wide cases with the Windows title bar retained.
// SHCALC_APP_DIR overrides the independent v2.0.25 copy or installed version.
// Set SHCALC_PYTHON to a Python executable with OpenCV for the map service.
const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {setTimeout: delay} = require('node:timers/promises');
const { createHash } = require('node:crypto');
const root = path.resolve(__dirname, '..');
const sceneMode = process.argv[2] === '--scene';
const installed = path.join(process.env.LOCALAPPDATA || '', 'Programs', '流形终端');
const updated = path.join(root, 'debug', 'liuxing', 'v2.0.25', '流形终端', 'app');
const app = path.resolve(process.env.SHCALC_APP_DIR || (fs.existsSync(path.join(updated, 'index.html')) ? updated : installed));
const port = Number(process.env.SHCALC_PORT || 18765);
const origin = 'http://127.0.0.1:' + port;
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

function driver() {
  const modulePath = require.resolve('puppeteer-core', {
    paths: [path.join(__dirname, 'liuxing-driver')],
  });
  return require(modulePath);
}

async function recognize(browser, input) {
  const hash = digest(input);
  const context = await browser.createBrowserContext();
  try {
    const page = await context.newPage();
    const trace = (...msg) => {
      if (process.env.SHCALC_TRACE) console.error(new Date().toISOString(), ...msg);
    };
    trace(hash.slice(0, 10), 'opening local app');
    const errors = [];
    page.on('dialog', async dialog => {
      trace('dialog', dialog.message().slice(0, 160));
      await dialog.dismiss();
    });
    page.on('pageerror', err => {
      const line = err.message.slice(0, 300);
      trace(line);
      errors.push(line);
    });
    page.on('requestfailed', req => {
      if (req.url().startsWith(origin)) trace('request failed', new URL(req.url()).pathname, req.failure()?.errorText);
    });
    const requests = {};
    page.on('response', res => {
      if (res.url().startsWith(origin) && /recognize-map|onnx$|\.wasm$|\.gz$|\.js$/.test(res.url())) {
        requests[new URL(res.url()).pathname] = res.status();
        trace(res.status(), new URL(res.url()).pathname);
      }
    });
    page.on('console', msg => {
      if (msg.text().startsWith('[flow]') && !msg.text().includes('正在识别截图')) trace(msg.text().slice(0, 220));
    });
    await page.setRequestInterception(true);
    page.on('request', req => {
      const url = new URL(req.url());
      const local = url.origin === origin &&
        !url.pathname.startsWith('/identity-feedback') &&
        (req.method() === 'GET' || ['/recognize-map', '/recognition-cache/sprite-color-templates'].includes(url.pathname));
      if (local || ['blob:', 'data:'].includes(url.protocol)) return req.continue();
      return req.abort();
    });
    await page.goto(origin + '/index.html?debug=1', {waitUntil: 'domcontentloaded'});
    trace('page loaded');
    await page.waitForFunction(() => typeof window.SHCalcDebug?.recognizeFullScreenshotFixture === 'function',
      {timeout: 30000});
    trace('calling full fixture');
    const result = await page.evaluate(async data => {
      const status = document.getElementById('spcalc-ocr-status');
      const progress = new MutationObserver(() => console.log('[flow]', status.innerText.slice(0, 130)));
      progress.observe(status, {childList: true, characterData: true, subtree: true});
      const blob = new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))]);
      const url = URL.createObjectURL(blob);
      try {
        const full = await window.SHCalcDebug.recognizeFullScreenshotFixture(url);
        const select = id => document.getElementById('spcalc-' + id);
        const debug = {};
        for (const [key, value] of Object.entries(select('ocr').dataset)) {
          if (!/^(last(Sprite|Tier|Operator|Identity|Local|Badge|Equipment|Ignored|Anchor|Capture|Input|Recognition|Stage|OcrScale)|maskedIdentityWorker|spriteTemplate)/.test(key)) continue;
          try { debug[key] = JSON.parse(value); } catch { debug[key] = value; }
        }
        const cards = [...select('roster-results').querySelectorAll('article[data-operator-id]')].map(card => ({
          operatorId: card.dataset.operatorId,
          text: card.innerText.split('\n').slice(0, 20),
          fields: Object.fromEntries([...card.querySelectorAll('[data-roster-setting]')]
            .map(el => [el.dataset.rosterSetting, el.value])),
        })).filter(card => card.operatorId);
        return {full, status: select('ocr-status').textContent, summary: select('roster-summary').textContent,
          review: select('identity-review-summary').textContent, cards, debug};
      } finally {
        progress.disconnect();
        URL.revokeObjectURL(url);
      }
    }, input.toString('base64'));
    return {imageSha256: hash, ...result, requests, errors};
  } finally {
    await context.close();
  }
}

async function run() {
  const files = process.argv.slice(2);
  const keepFrame = files[0] === '--fixtures-keep-frame';
  const fixtures = keepFrame || files[0] === '--fixtures';
  if (fixtures && files.length !== 2) throw new Error('Usage: node tools/run_liuxing.cjs --fixtures <old-app/assets>');
  if (!files.length) throw new Error('Usage: node tools/run_liuxing.cjs <screenshot> [...]');
  const index = fs.readFileSync(path.join(app, 'index.html'));
  const indexSha256 = digest(index);
  const versionFile = [path.join(app, 'VERSION.json'), path.join(app, '..', 'VERSION.json')].find(f => fs.existsSync(f));
  const version = versionFile && JSON.parse(fs.readFileSync(versionFile, 'utf8').replace(/^\uFEFF/, '')).version;
  const modelSha256 = digest(fs.readFileSync(path.join(app, 'assets/operator-model/sprite-model.onnx')));
  let check;
  for (let i = 0; i < 30; i++) {
    try {
      check = await fetch(origin + '/index.html', {redirect: 'error', signal: AbortSignal.timeout(5000)});
      break;
    } catch (err) {
      if (i === 29) throw err;
      await delay(250);
    }
  }
  if (!check.ok || digest(new Uint8Array(await check.arrayBuffer())) !== indexSha256)
    throw new Error('The local service does not match the selected 流形终端 installation.');
  const browser = await driver().launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless: true, pipe: true, protocolTimeout: sceneMode ? 85000 : 300000,
    args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
  });
  try {
    if (sceneMode) {
      // Separate browser contexts keep duplicate operators and independent
      // roster decisions from competing across the field and reserve.
      const regions = await Promise.all(files.slice(1).map(async file => {
        const result = await recognize(browser, fs.readFileSync(file));
        const {lastSpriteMatches, lastIdentityOnlyMatches, lastLocalSpriteAccepted} = result.debug;
        if (result.full.mode !== 'ocr' || result.debug.lastLocalSpriteRecognitionError ||
            !Array.isArray(lastSpriteMatches) || (lastSpriteMatches.length &&
            result.requests['/assets/operator-model/sprite-model.onnx'] !== 200)) {
          throw new Error('Local model did not return complete results');
        }
        const matches = lastSpriteMatches.map(({anchor, identityTop3, operator, score, fullRosterIdentity}) =>
          ({anchor, identityTop3, operator, score, form: fullRosterIdentity?.form}));
        return {matches, cards: result.cards, identities: lastIdentityOnlyMatches || [],
          accepted: lastLocalSpriteAccepted || []};
      }));
      process.stdout.write(JSON.stringify({version, modelSha256, regions}));
      return;
    }
    const dir = path.join(root, 'debug', 'liuxing', new Date().toISOString().replace(/[:.]/g, '-'));
    fs.mkdirSync(dir, {recursive: true});
    const inputs = fixtures ? await require('./liuxing_fixtures.cjs')(browser, files[1], dir, keepFrame) : files;
    console.log(JSON.stringify({version, dir, cases: inputs.length}));
    for (const file of inputs) {
      try {
        const result = await recognize(browser, fs.readFileSync(file));
        const out = path.join(dir, result.imageSha256 + '.json');
        fs.writeFileSync(out, JSON.stringify({version, modelSha256, indexSha256, ...result}, null, 2));
        console.log(JSON.stringify({out, mode: result.full.mode, status: result.status, summary: result.summary,
          review: result.review, cards: result.cards.length, accepted: result.debug.lastLocalSpriteAccepted,
          nonPreset: result.debug.lastIdentityOnlyMatches?.filter(m => m.status === 'accepted').map(m => m.name),
          errors: result.errors}));
        if (!result.full.mode || result.debug.lastLocalSpriteRecognitionError ||
            result.requests['/assets/operator-model/sprite-model.onnx'] !== 200) process.exitCode = 1;
      } catch (error) {
        console.error(path.basename(file), error.stack);
        process.exitCode = 1;
      }
    }
  } finally {
    await browser.close();
  }
}

async function main() {
  const cache = sceneMode ? path.dirname(path.resolve(process.argv[3]))
    : path.join(root, 'debug', 'liuxing', 'server-' + port);
  fs.mkdirSync(cache, {recursive: true});
  const service = spawn(process.execPath, [path.join(app, 'server.mjs')], {
    cwd: app, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
    env: {...process.env, SHCALC_PORT: String(port), APPDATA: cache},
  });
  service.stderr.on('data', data => console.error(data.toString().slice(0, 250)));
  const cleanup = () => { if (service.exitCode === null) service.kill(); };
  // Close our server and the Edge pipe before the desktop worker times out.
  const watchdog = sceneMode ? setTimeout(() => process.exit(1), 105000) : null;
  process.once('exit', cleanup);
  try {
    await run();
  } finally {
    if (watchdog) clearTimeout(watchdog);
    cleanup();
    process.off('exit', cleanup);
  }
}

main().catch(err => {
  console.error(err.stack);
  process.exitCode = 1;
});
