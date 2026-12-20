// Original v2.0.14 fixtures. Coordinates in source pixels, bottom exclusive.
// Keep the covenant strip for the full pipeline. Pad below the field so that
// cutting off bench and equipment never stretches sprites or shifts badges.
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const sha = data => createHash('sha256').update(data).digest('hex');

// [width, height, title bar, field bottom, shop state, optional equipment overlap]
// The last row overlaps an equipment badge on two boards. Only exclude that
// rectangle, keeping the fourth row's feet in the rest of the frame.
const cases = {
  'benchmark-operator-2': [1280, 749, 29, 432, 'closed'],
  'pc-covenant-test': [1280, 748, 31, 500, 'closed', [588, 435, 100, 65]],
  'pc-operators-missing-test': [1280, 748, 31, 500, 'closed', [588, 435, 100, 65]],
  'pc-dark-covenants-test': [1920, 1026, 38, 684, 'closed', [1293, 618, 38, 40]],
  'operator-mobile-test': [2400, 1080, 0, 710, 'mobile'],
  'candlelight-roster-test': [2564, 1500, 58, 864, 'closed'],
  'operator-mobile-variant-test': [1920, 908, 0, 598, 'mobile'],
  'operator-mobile-variant-mobile-test': [1920, 864, 0, 568, 'mobile'],
  'operator-mobile-variant-mobile-2400-test': [2400, 1080, 0, 710, 'mobile'],
  'benchmark-operator-1': [1920, 1026, 38, 555, 'open'],
  'pc-lit-covenants-new-test': [1920, 1026, 38, 555, 'open'],
};

module.exports = async function prepare(browser, assets, dir, keepFrame = false) {
  const page = await browser.newPage();
  const index = [];
  const unique = new Map();
  try {
    for (const [name, original] of Object.entries(cases)) {
      // 1280-wide Windows captures can be classified as emulator after trimming.
      if (keepFrame && original[0] !== 1280) continue;
      const spec = [...original];
      if (keepFrame) spec[2] = 0;
      const source = fs.readFileSync(path.join(assets, name + '.png'));
      const [width, height, top, bottom, group, exclude] = spec;
      const encoded = await page.evaluate(async (data, spec) => {
        const [w, h, top, bottom, , exclude] = spec;
        const image = await createImageBitmap(new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))]));
        if (image.width !== w || image.height !== h) throw new Error('Unexpected fixture dimensions');
        const canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h - top;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#202020';
        ctx.fillRect(0, 0, w, canvas.height);
        ctx.drawImage(image, 0, top, w, bottom - top, 0, 0, w, bottom - top);
        if (exclude) ctx.fillRect(exclude[0], exclude[1] - top, exclude[2], exclude[3]);
        image.close();
        return canvas.toDataURL('image/png').split(',')[1];
      }, source.toString('base64'), spec);
      const input = Buffer.from(encoded, 'base64');
      const hash = sha(input);
      if (!unique.has(hash)) {
        const file = path.join(dir, name + '.png');
        fs.writeFileSync(file, input);
        unique.set(hash, file);
      }
      index.push({name, group, width, height, top, bottom, exclude, sourceSha256: sha(source),
        imageSha256: hash, input: path.basename(unique.get(hash)), result: hash + '.json'});
    }
    fs.writeFileSync(path.join(dir, 'fixtures.json'), JSON.stringify(index, null, 2));
    return [...unique.values()];
  } finally {
    await page.close();
  }
};
