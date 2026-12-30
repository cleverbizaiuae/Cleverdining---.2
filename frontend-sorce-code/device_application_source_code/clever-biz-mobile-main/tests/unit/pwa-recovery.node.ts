import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  isStaleChunkError,
  markAppReady,
  recoverFromStaleChunk,
} from "../../src/lib/pwaRecovery.ts";

assert.equal(
  isStaleChunkError(new TypeError("Failed to fetch dynamically imported module: /assets/SuccessPage-old.js")),
  true,
);
assert.equal(isStaleChunkError(new Error("Importing a module script failed.")), true);
assert.equal(isStaleChunkError(new Error("Network request failed")), false);

let recoveryCalls = 0;
let readyCalls = 0;
Object.defineProperty(globalThis, "window", {
  configurable: true,
  value: {
    __forceFreshAppReload: async () => {
      recoveryCalls += 1;
      return true;
    },
    __markAppReady: () => {
      readyCalls += 1;
    },
  },
});

assert.equal(
  await recoverFromStaleChunk(new Error("ChunkLoadError: Loading chunk 7 failed")),
  true,
);
assert.equal(await recoverFromStaleChunk(new Error("ordinary application error")), false);
markAppReady();
assert.equal(recoveryCalls, 1);
assert.equal(readyCalls, 1);
delete (globalThis as { window?: unknown }).window;

const projectRoot = fileURLToPath(new URL("../../", import.meta.url));
const indexHtml = readFileSync(new URL("../../index.html", import.meta.url), "utf8");
const netlifyConfig = readFileSync(new URL("../../netlify.toml", import.meta.url), "utf8");
const recoveryModule = readFileSync(new URL("../../public/stale-asset-recovery.js", import.meta.url), "utf8");

assert.match(indexHtml, /navigator\.serviceWorker\.getRegistrations\(\)/);
assert.match(indexHtml, /caches\.keys\(\)/);
assert.match(indexHtml, /__forceFreshAppReload/);
assert.match(indexHtml, /__markAppReady/);
assert.match(indexHtml, /id="app-recovery-retry"/);

assert.match(
  netlifyConfig,
  /from = "\/assets\/\*"\s+to = "\/stale-asset-recovery\.js"\s+status = 200/s,
  `Missing asset guard not found in ${projectRoot}netlify.toml`,
);
assert.ok(
  netlifyConfig.indexOf('from = "/assets/*"') < netlifyConfig.indexOf('from = "/*"'),
  "The stale-asset guard must run before the SPA fallback",
);
assert.match(recoveryModule, /navigator\.serviceWorker\.getRegistrations\(\)/);
assert.match(recoveryModule, /caches\.keys\(\)/);
assert.match(recoveryModule, /export default function StaleAssetRecovery/);

console.log("PWA stale-deployment recovery checks passed");
