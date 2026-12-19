// Rollup 4 loads a native binding (@rollup/rollup-<platform>.node). On machines
// where Application Control blocks that binary, the build fails with
// ERR_DLOPEN_FAILED. This script detects that case and swaps node_modules/rollup
// for a junction to the pure-WASM build (@rollup/wasm-node), which needs no
// native code. Where the native binary works, it does nothing.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const rollupDir = path.join(root, "node_modules", "rollup");
const wasmDir = path.join(root, "node_modules", "@rollup", "wasm-node");

function rollupLoads() {
  try {
    require(path.join(rollupDir, "dist", "shared", "rollup.js"));
    return true;
  } catch {
    return false;
  }
}

if (fs.existsSync(rollupDir) && fs.existsSync(wasmDir) && !rollupLoads()) {
  const stat = fs.lstatSync(rollupDir);
  if (stat.isSymbolicLink()) {
    fs.rmSync(rollupDir, { force: true });
  } else {
    fs.rmSync(rollupDir, { recursive: true, force: true });
  }
  fs.symlinkSync(wasmDir, rollupDir, "junction");
  console.log("rollup: native binding unavailable; using @rollup/wasm-node");
}
