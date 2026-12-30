---
name: browser-support
description: Use when a decision depends on which browsers support something — adopting a CSS feature, a JavaScript or web API, an image, media or font format (AVIF, WebP, JPEG XL, WOFF2), or a polyfill; setting or changing a project's browser floor (a browserslist query, `.browserslistrc`, a "Baseline" target); or briefing a human on any such choice. Fires on "is X supported", "can we use X", "which browsers", "older devices", "fallback", "caniuse", "Baseline", "browserslist". Covers the coverage assessment every browser decision carries (who is covered and who is not, as a share of global use and against the project's floor, citing the dataset and its version), how to measure it from the project's own install, and why a Baseline date is never a first-support date.
---

# Browser support decisions

## The rule

**A browser-compatibility decision reaches the human with a coverage assessment**: who is covered
and who is not, as a share of global use and against the project's stated floor, citing the dataset
and its version. Never a date alone, and never "supported everywhere" without the numbers under it.

**A dataset's dates mean what that dataset defines them to mean.** Baseline "widely available" is
never stated as "first supported", or as "available only since".

Why this is a rule: a briefing once gave an image format's Baseline widely-available date as the
date browsers gained it. The reader concluded only recent devices could show it and rejected the
option, though every browser in the project's accepted floor supported it; that date fell 30 months
after the last engine shipped the format. The decision was right on its premise and the premise was
wrong, which no review of the decision itself can catch.

## The terms

- **Browser floor**: the oldest browser versions a project supports, usually written as a
  browserslist query in `.browserslistrc`, a `browserslist` key in `package.json`, or a shared
  config package.
- **browserslist**: the library that turns a query (`"> 0.5%, last 2 versions"`,
  `"baseline widely available on 2026-11-07"`) into a list of browser versions, and sums their share
  of use (`coverage()`, or the CLI's `--coverage`).
- **caniuse-lite**: the compact form of caniuse.com's data that browserslist reads. Per feature, a
  support flag for every browser version (`y` full, `a` partial, `n` none, plus prefix and flag
  marks); per browser version, `usage_global`, its percent of global page views. Its package
  version (`1.0.30001826`) is the dataset version to cite: usage shares move every month.
- **Global use** is caniuse's StatCounter-derived share of page views worldwide, not the project's
  audience. Where the project has its own analytics, give both and say which is which.
- **Baseline** (the W3C WebDX group's `web-features` data): **newly available** is the date the last
  of the core browser set (Chrome, Edge, Firefox and Safari on desktop; Chrome, Firefox and Safari on
  mobile) shipped a feature; **widely available** is 30 months after that. Widely available is a
  statement of maturity. **First support** is per engine and is always earlier: read it from
  caniuse (below), not from Baseline. A feature's two dates are in `web-features` where the project
  has it: `node -p 'JSON.stringify(require("web-features").features.<id>.status)'` gives
  `baseline_low_date` (newly) and `baseline_high_date` (widely); its ids are not always caniuse's.

## The assessment

Run everything from the **project's own root**, against its own install: its browserslist and
caniuse-lite versions are the dataset the project actually ships with. Do not run
`update-browserslist-db` as part of an assessment; that changes a dependency. Report the version you
read and, if it is old, say so.

1. **Find the floor.** No stated floor is itself a finding for the human: the decision has nothing
   to be measured against until one exists.
2. **The floor's coverage:** `npx --no-install browserslist --coverage "<floor query>"`.
3. **The feature's support,** with its caniuse id (the last part of its caniuse.com URL, for
   example `avif`, `css-container-queries`):

   ```sh
   node -e '
   const { feature, agents } = require("caniuse-lite");
   const bl = require("browserslist");
   const [id, floor] = process.argv.slice(1);
   const f = feature(require(`caniuse-lite/data/features/${id}`));
   const flag = (b, v) => (f.stats[b] || {})[v] || "n";
   let full = 0, partial = 0;
   for (const b of Object.keys(f.stats))
     for (const v of Object.keys(f.stats[b])) {
       const u = agents[b].usage_global[v] || 0;
       if (flag(b, v).startsWith("y")) full += u; else if (flag(b, v).startsWith("a")) partial += u;
     }
   const first = {};
   for (const b of ["chrome", "edge", "firefox", "safari", "ios_saf", "samsung", "and_chr"])
     first[b] = agents[b].versions.filter(Boolean).find((v) => flag(b, v).startsWith("y")) || "none";
   const lacking = floor ? bl(floor).filter((x) => !flag(...x.split(" ")).startsWith("y")) : [];
   console.log(JSON.stringify({ id, full: full.toFixed(2), partial: partial.toFixed(2), first,
     floorLacking: lacking, caniuseLite: require("caniuse-lite/package.json").version,
     browserslist: require("browserslist/package.json").version }, null, 1));
   ' <caniuse-id> "<floor query>"
   ```

   **A trap this avoids:** caniuse-lite keys its versions as object properties, and JavaScript
   enumerates integer-like keys (`"27"`) before the others (`"16.4"`), so "the first key marked `y`"
   is not the first version. Read release order from `agents[b].versions`. Measured 2026-12-12: the
   naive loop gave Safari 27 for AVIF; release order gives 16.4.

4. **Who is not covered**, by name: the floor browsers lacking it, and, when the feature's global
   share is below the floor's, what the gap is made of. A fallback that covers them changes the
   decision, so say whether one exists and what it costs.

## The report

Lead with the answer the decision needs, then the numbers, each with its source:

```text
AVIF against the floor "baseline widely available on 2026-11-07":
- The floor covers 88.46% of global use; every browser in it decodes AVIF.
- AVIF itself is fully supported by 96.69% of global use.
- First full support: Chrome 85, Edge 121, Firefox 93, Safari 16.4 (iOS 16.0).
- Baseline newly available 2024-01-25, widely available 2026-07-25: the second date is
  30 months after the first, not when support began.
- Not covered: none inside the floor; outside it, browsers older than those versions.
Source: caniuse-lite 1.0.30001826 via browserslist 4.29.6 and web-features, the project's own
install, read 2026-12-12.
```

Where the human reads the briefing aloud or on a phone, keep the facts and drop the table.
