#!/usr/bin/env node
import { builtinModules } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'vite-plus'

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const nodeExternals = [...builtinModules, ...builtinModules.map((mod) => `node:${mod}`)]

await build({
  configFile: false,
  publicDir: false,
  root: projectRoot,
  resolve: {
    tsconfigPaths: true,
    alias: { '~@': projectRoot },
  },
  ssr: {
    noExternal: true,
    external: nodeExternals,
  },
  build: {
    ssr: path.resolve(projectRoot, 'server/node.ts'),
    outDir: path.resolve(projectRoot, 'dist/server'),
    emptyOutDir: true,
    target: 'node24',
    sourcemap: false,
    rollupOptions: {
      external: nodeExternals,
      output: {
        format: 'esm',
        entryFileNames: 'index.mjs',
      },
    },
  },
})
