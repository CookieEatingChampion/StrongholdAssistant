// Offline dataset builder. Run from this repo with Node and a local Stronghold-Protocol checkout.
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const root = path.resolve(__dirname, '..');
const source = path.resolve(process.argv[2] || path.join(root, '../Stronghold-RL/Stronghold-Protocol'));
const puppeteer = createRequire(path.join(source, 'package.json'))('puppeteer-core');
const json = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const { operators, season } = json(path.join(root, 'assets/data/operators.json'));
const { chars } = json(path.join(source, 'data/assets.json'));
const out = path.join(root, 'debug', 'spine', season);
const retryMissing = process.argv[3] === '--missing';
const limit = retryMissing ? operators.length : Number(process.argv[3] || operators.length);
const views = ['front', 'back'];
const frames = 8;

async function setup(page) {
  await page.setOfflineMode(true);
  const loader = fs.readFileSync(path.join(source,'public/js/themeSpine.js'),'utf8');
  await page.addScriptTag({content:loader.replace(/^export /gm,'')});
  for (const file of ['pixi.min.js', 'pixi-spine.js'])
    await page.addScriptTag({path: path.join(source, 'public/vendor', file)});
  await page.evaluate(() => {
    window.renderer = new PIXI.Renderer({ width: 256, height: 256, backgroundAlpha: 0,
      antialias: true, preserveDrawingBuffer: true });
  });
}

async function render(entry, count) {
  const bytes = s => new Blob([Uint8Array.from(atob(s), c => c.charCodeAt(0))]);
  const skeleton = await loadSpineFromBlobs({
    atlas:new Blob([entry.atlas]), skel:bytes(entry.skel), pages:entry.pages
  });
  const actor = new PIXI.spine.Spine(skeleton);
  actor.autoUpdate = false;
  const track = actor.state.setAnimation(0, entry.anims.idle, true);
  actor.update(0);
  const step = track.animation.duration / count;
  let radius = 1;
  for (let i = 0; i < count; i++) {
    const b = actor.getLocalBounds();
    radius = Math.max(radius, Math.abs(b.x), Math.abs(b.right), -b.y * .59, b.bottom * 3);
    actor.update(step);
  }
  actor.scale.set(112 / radius);
  actor.position.set(128, 208);
  const images = [];
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 256;
  const ctx = canvas.getContext('2d');
  ctx.setTransform(-1, 0, 0, 1, 256, 0);
  for (let attempt = 0; attempt < 5; attempt++) {
    images.length = 0;
    let clipped = false;
    for (let i = 0; i < count; i++) {
      renderer.render(actor);
      ctx.clearRect(0,0,256,256);
      ctx.drawImage(renderer.view,0,0);
      const rgba = ctx.getImageData(0,0,256,256).data;
      for (let j = 0; j < 256; j++) {
        if ([j, 65280+j, j*256, j*256+255].some(k => rgba[k*4+3] > 10)) clipped = true;
      }
      images.push(renderer.view.toDataURL().split(',')[1], canvas.toDataURL().split(',')[1]);
      actor.update(step);
    }
    if (!clipped) break;
    if (attempt === 4) throw Error('Clipped idle pose');
    actor.scale.set(actor.scale.x * .8);
  }
  actor.destroy({children:true});

  return images;
}

async function main() {
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless: true, protocolTimeout: 20000, args: ['--use-angle=swiftshader', '--disable-background-networking']
  });
  const report = {season, frames, size:256, anchor:[128,208], rendered:[], missing:[], errors:[]};
  try {
    let page;
    if (retryMissing) {
      const prior = json(path.join(out,'manifest.json'));
      if (prior.season !== season || prior.frames !== frames || prior.errors.length)
        throw Error('素材清单不兼容，请完整生成');
      report.rendered.push(...prior.rendered);
    }
    const done = new Set(report.rendered);
    const selected = operators.slice(0,limit).filter(op => views.some(view => !done.has(op.charId+'/'+view)));
    for (const [index,op] of selected.entries()) {
      if (index % 8 === 0) {
        if (page) await page.close();
        page = await browser.newPage();
        await setup(page);
      }
      const id = op.charId;
      const model = op.formId || id;
      if (![id,model].every(k => /^char_\w+$/.test(k))) throw Error(id);
      for (const view of views) {
        const entry = chars[model]?.spine?.[view];
        const key = id + '/' + view;
        if (done.has(key)) continue;
        if (!entry?.skel) { report.missing.push(key); continue; }
        try {
          const directoryIn = path.join(source,'public/assets/spine/op',model,view);
          const read = (name,encoding) => fs.readFileSync(path.join(directoryIn,path.basename(name)),encoding);
          const images = await page.evaluate(render, {
            anims:entry.anims, skel:read(entry.skel,'base64'), atlas:read(entry.atlas,'utf8'),
            pages:Object.fromEntries(entry.textures.map(t=>[path.basename(t),'data:image/png;base64,'+read(t,'base64')]))
          }, frames);
          const directory = path.join(out, key);
          fs.mkdirSync(directory, {recursive:true});
          images.forEach((s,i) => fs.writeFileSync(path.join(directory,
            'idle_' + Math.floor(i/2) + (i%2 ? '_mirror' : '') + '.png'), Buffer.from(s,'base64')));
          report.rendered.push(key);
        } catch (e) {
          report.errors.push([key,e.message]);
          if (report.errors.length < 4) console.error(key,e.message);
          if (report.errors.length >= 5 && !report.rendered.length) throw e;
        }
      }
    }
    fs.mkdirSync(out, {recursive:true});
    fs.writeFileSync(path.join(out,limit < operators.length || report.errors.length ? 'preview.json' : 'manifest.json'),
      JSON.stringify(report,null,2));
    console.log('Rendered', report.rendered.length, 'missing',report.missing.length,'errors',report.errors.length);
    if (report.errors.length) process.exitCode=1;
  } finally { await browser.close(); }
}
main().catch(e => { console.error(e); process.exitCode=1; });
