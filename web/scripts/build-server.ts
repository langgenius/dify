#!/usr/bin/env node
import { builtinModules } from 'node:module'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { build } from 'vite-plus'

const defaultProjectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const nodeExternals = [...builtinModules, ...builtinModules.map((mod) => `node:${mod}`)]

export async function buildServerBundle(projectRoot = defaultProjectRoot) {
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
      ssr: true,
      outDir: path.resolve(projectRoot, 'dist/server'),
      emptyOutDir: true,
      target: 'node24',
      sourcemap: false,
      rolldownOptions: {
        input: {
          index: path.resolve(projectRoot, 'server/node.ts'),
          'node-app': path.resolve(projectRoot, 'server/node-app.ts'),
        },
        external: nodeExternals,
        output: {
          format: 'esm',
          entryFileNames: '[name].mjs',
        },
      },
    },
  })
}

const entryArg = process.argv[1]
const isDirectExecution =
  typeof entryArg === 'string' &&
  path.resolve(entryArg) === path.resolve(fileURLToPath(import.meta.url))

if (isDirectExecution) {
  await buildServerBundle()
}
