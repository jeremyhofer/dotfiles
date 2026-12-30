const { chromium } = require('playwright');
const [url, out, scale, width, selsRaw, probesRaw, scheme, height, waitFor, tokensRaw] = process.argv.slice(2);
const split = s => s.split('\n').map(x => x.trim()).filter(Boolean);
(async () => {
  const browser = await chromium.launch();              // headless: the default, and not overridable here
  const page = await browser.newPage({
    viewport: { width: Number(width), height: Number(height) },
    deviceScaleFactor: Number(scale),                   // native scale, so 1px detail survives
    ...(scheme ? { colorScheme: scheme } : {}),         // render the media condition, not just the default
  });
  await page.goto(url, { waitUntil: 'networkidle' });
  if (waitFor) await page.locator(waitFor).first().waitFor({ state: 'visible', timeout: 15000 });
  await page.screenshot({ path: `${out}/full.png`, fullPage: true });
  console.log(`full      ${out}/full.png`);
  let i = 0, missed = 0;
  for (const sel of split(selsRaw)) {
    const el = page.locator(sel).first();
    if (await el.count() === 0) { console.log(`MISSING   selector matched nothing: ${sel}`); missed++; continue; }
    const p = `${out}/crop-${++i}.png`;
    await el.screenshot({ path: p });
    const box = await el.boundingBox();
    const doc = await page.evaluate(() => ({ w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight }));
    const frac = box && doc.w && doc.h ? (box.width * box.height) / (doc.w * doc.h) : 0;
    console.log(`crop      ${p}   (${sel})`);
    // Selecting a page-level wrapper produces a "crop" the size of the page, which loses the
    // native-scale benefit silently -- and a wrapper class is the easiest selector to reach for.
    if (frac > 0.5) console.log(`WARNING   that crop is ${Math.round(frac*100)}% of the page: it will be scaled down like the full shot. Select a smaller element.`);
  }
  for (const sel of split(probesRaw)) {
    const got = await page.evaluate(s => {
      const e = document.querySelector(s); if (!e) return null;
      const c = getComputedStyle(e); const o = {};
      for (const k of ['color','backgroundColor','borderTop','borderBottom','fontSize','fontWeight','padding','margin','display','visibility','opacity']) o[k] = c[k];
      return o;
    }, sel);
    console.log(`probe     ${sel}\n${got ? JSON.stringify(got, null, 2).split('\n').map(l=>'          '+l).join('\n') : '          (no match)'}`);
  }
  for (const tok of split(tokensRaw)) {
    const v = await page.evaluate(t => {
      const e = document.querySelector(':root');
      return getComputedStyle(e).getPropertyValue(t);
    }, tok);
    console.log(`token     ${tok} -> ${v && v.trim() ? v.trim() : 'UNDEFINED (this is the typo signature)'}`);
  }
  await browser.close();
  // A --selector that matches nothing is a FAILURE, not a note. The crop is the entire product:
  // a selector typo is the likeliest single mistake here, and on exit 0 it leaves the reviewer
  // holding only the full-page shot -- which is the scaled-down false confidence this tool exists
  // to remove. It would fail back INTO the original bug, quietly, reporting success.
  // Found 2026-08-30, validating against real pages.
  if (missed > 0) { console.error(`ui-shot: ${missed} selector(s) matched nothing -- no crop was produced`); process.exit(1); }
})().catch(e => { console.error('ui-shot: ' + e.message); process.exit(1); });
