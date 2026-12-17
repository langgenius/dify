# Agent Faces v5.2 Auto-Avatar Assets

Browser-side automatic Agent and App avatar generation uses self-hosted static assets under
`web/public/agent-faces/`, vendored from the Agent Faces v5.2 developer kit (`model5/`) and
`onnxruntime-web@1.31.1` (`vendor/ort/`, MIT license in
`web/public/agent-faces/vendor/ort/LICENSE.txt`).

## Included static assets (`web/public/agent-faces/`)

- `model5/maskgit_v52.onnx`: quantized int8 4.9M-parameter MaskGIT model.
- `model5/cond.json`: attribute vocabularies, sampling constants, and float32 condition tables.
- `model5/text_attrs.json`: hashed n-gram int8 text classifier (`eyes`, `top`, `weight`, `temp`).
- `model5/palette.json`: background, ink, and 8 accent/layer pairs (4 warm `[0..3]`, 4 cool `[4..7]`).
- `model5/library.json`: 300-face deterministic fallback library.
- `vendor/ort/{ort.wasm.min.mjs,ort-wasm-simd-threaded.mjs,ort-wasm-simd-threaded.wasm}`: CPU/WASM
  runtime build only (no WebGL/WebGPU bundles).

## Loading and threading policy

- Assets are lazy-loaded on demand from `${basePath}/agent-faces/` (respecting the deployment
  `basePath`) and never fall back to a third-party CDN.
- If ONNX Runtime Web initialization or inference fails, `runtime.ts` degrades automatically to
  `model5/library.json`.
- WASM thread selection is left to `onnxruntime-web`'s built-in defaults (1 thread unless
  `globalThis.crossOriginIsolated` is `true`, in which case up to 4 threads).

## Code coupling and updates

`spec.ts` and `runtime.ts` in this directory are coupled to the v5.2 asset schemas, 4-class 20×20
grid encoding, 4-warm/4-cool palette ordering, and MaskGIT sampling schedule.

When updating model exports or `onnxruntime-web`:

1. Replace the matching `web/public/agent-faces/model5/*` export files and/or extract the CPU/WASM
   files and license from the target `onnxruntime-web` npm tarball into
   `web/public/agent-faces/vendor/ort/`, updating `LICENSE.txt` if the version or license text
   changes.
2. Keep `packages/tooling/ignores.ts` and `web/vite.config.ts` (`forceRerunTriggers` and coverage
   exclusions) aligned so vendored assets are served verbatim and trigger test reruns on `--changed`.
3. Re-verify Python/browser parity from `web/`:

```sh
vp test run --project unit app/components/base/auto-avatar/__tests__/spec.spec.ts
vp test run --project browser app/components/base/auto-avatar/__tests__/runtime.browser.spec.tsx
```
