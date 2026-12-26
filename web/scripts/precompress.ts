#!/usr/bin/env node
import { readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { availableParallelism } from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import zlib from 'node:zlib'

const COMPRESSIBLE_FILE_RE = /\.(?:css|ico|js|json|mjs|svg|ttf|txt|wasm)$/
/** The server does not compress smaller files either. */
const MIN_BYTES = 1024

const gzip = promisify(zlib.gzip)

/**
 * Writes `.gz` files next to the static files, so the server does not compress them again for every
 * request. Brotli files would be smaller, but browsers accept them over HTTPS only, so they would
 * come on top of the gzip files and make the image larger.
 */
export async function precompress(directory: string, concurrency = availableParallelism()) {
  const entries = await readdir(directory, { recursive: true, withFileTypes: true })
  const files = entries
    .filter((entry) => entry.isFile() && COMPRESSIBLE_FILE_RE.test(entry.name))
    .map((entry) => path.join(entry.parentPath, entry.name))

  const compressNext = async () => {
    for (let file = files.pop(); file; file = files.pop()) {
      const source = await readFile(file)
      const output = source.length < MIN_BYTES ? null : await gzip(source, { level: 9 })
      if (output && output.length < source.length) {
        await writeFile(`${file}.gz`, output)
      } else {
        // Rerunning over a previous build must not leave a stale `.gz` next to a
        // replaced asset that is now too small or no longer benefits from gzip:
        // the server would keep serving the old bytes to gzip clients.
        await rm(`${file}.gz`, { force: true })
      }
    }
  }
  await Promise.all(Array.from({ length: concurrency }, compressNext))
}

if (import.meta.main) {
  // zlib runs on the libuv thread pool, which has four threads by default.
  process.env.UV_THREADPOOL_SIZE ??= String(availableParallelism())
  await precompress(fileURLToPath(new URL('../dist/client', import.meta.url)))
}
