#!/usr/bin/env node
import { readdir, readFile, writeFile } from 'node:fs/promises'
import { availableParallelism } from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import zlib from 'node:zlib'

const COMPRESSIBLE_FILE_RE = /\.(?:css|ico|js|json|mjs|svg|ttf|txt|wasm)$/
/** The server does not compress smaller files either. */
const MIN_BYTES = 1024

const brotli = promisify(zlib.brotliCompress)
const gzip = promisify(zlib.gzip)

/**
 * Writes `.br` and `.gz` files next to the static files, so the server does not compress them again
 * for every request. Browsers accept Brotli over HTTPS only, so plain HTTP deployments need gzip.
 */
export async function precompress(directory: string, concurrency = availableParallelism()) {
  const entries = await readdir(directory, { recursive: true, withFileTypes: true })
  const files = entries
    .filter((entry) => entry.isFile() && COMPRESSIBLE_FILE_RE.test(entry.name))
    .map((entry) => path.join(entry.parentPath, entry.name))

  const compressNext = async () => {
    for (let file = files.pop(); file; file = files.pop()) {
      const source = await readFile(file)
      if (source.length < MIN_BYTES) continue
      const outputs = [
        ['.br', await brotli(source)],
        ['.gz', await gzip(source, { level: 9 })],
      ] as const
      for (const [extension, output] of outputs)
        if (output.length < source.length) await writeFile(file + extension, output)
    }
  }
  await Promise.all(Array.from({ length: concurrency }, compressNext))
}

if (import.meta.main) {
  // zlib runs on the libuv thread pool, which has four threads by default.
  process.env.UV_THREADPOOL_SIZE ??= String(availableParallelism())
  await precompress(fileURLToPath(new URL('../dist/client', import.meta.url)))
}
