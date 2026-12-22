import { defineConfig } from 'vite-plus'

export default defineConfig({
  pack: {
    clean: true,
    deps: { neverBundle: true },
    // `onSuccess` emits declarations with the same tsrs CLI as `type-check`.
    dts: false,
    entry: ['src/**/*.ts'],
    format: ['esm'],
    onSuccess: 'tsrs -p tsconfig.json --emitDeclarationOnly',
    outDir: 'dist',
    fixedExtension: false,
    platform: 'node',
    root: 'src',
    target: 'node24',
    // The mapper hashes its sibling modules to invalidate cached compiler output.
    unbundle: true,
  },
})
