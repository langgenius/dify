import { mkdir, mkdtemp, readdir, rename, rm, writeFile } from 'node:fs/promises'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { unzipSync } from 'fflate'
import { CALL_FLAG } from '@/call/flags'
import { BaseError, unknownError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { flagToken } from '@/util/flag-name'

const STAGING_PREFIX = '.difyctl-'
const DIRECTORY_SUFFIX = '/'
const PARENT = '..'
const CREATE_ONLY = 'wx'

type Files = Readonly<Record<string, Uint8Array>>

function badArchive(message: string, cause?: unknown): BaseError {
  return new BaseError({ code: ErrorCode.ServerError, message, cause })
}

// Not fflate's async `unzip`: it starts a worker, which a compiled binary may not be able to load.
function readZip(bytes: Uint8Array): Files {
  try {
    return unzipSync(bytes)
  } catch (cause) {
    throw badArchive('the server sent a zip that cannot be read', cause)
  }
}

function placeIn(root: string, name: string): string {
  const path = resolve(root, name)
  const inside = relative(root, path)
  if (inside === '' || inside === PARENT || inside.startsWith(PARENT + sep) || isAbsolute(inside))
    throw badArchive(`the server sent a zip with an unsafe path: ${name}`)
  return path
}

async function assertEmpty(folder: string): Promise<void> {
  if ((await readdir(folder)).length === 0) return
  throw new BaseError({
    code: ErrorCode.UsageInvalidFlag,
    message: `${folder} is not empty; not overwriting it`,
    hint: `pass ${flagToken(CALL_FLAG.Into)} a new or empty folder`,
  })
}

async function writeTree(root: string, files: Files): Promise<number> {
  const targets = Object.entries(files)
    .filter(([name]) => !name.endsWith(DIRECTORY_SUFFIX))
    .map(([name, bytes]) => ({ path: placeIn(root, name), bytes }))
  for (const { path, bytes } of targets) {
    await mkdir(dirname(path), { recursive: true })
    await writeFile(path, bytes, { flag: CREATE_ONLY })
  }
  return targets.length
}

/** Moves everything in `staging` up into the empty `folder`, or nothing. */
async function publish(staging: string, folder: string): Promise<void> {
  const moved: string[] = []
  try {
    for (const name of await readdir(staging)) {
      await rename(join(staging, name), join(folder, name))
      moved.push(name)
    }
  } catch (cause) {
    const back = await Promise.allSettled(
      moved.map((name) => rename(join(folder, name), join(staging, name))),
    )
    const left = moved.filter((_, index) => back[index]?.status === 'rejected')
    if (left.length > 0) {
      throw unknownError(
        `failed to unpack, and part of the app is still in ${folder}: ${left.join(', ')}`,
        cause,
      )
    }
    throw cause
  }
}

/**
 * Unpacks a zip into a new or empty folder and returns the number of files. The tree is staged inside the
 * folder first: a half-written folder could be sent back later, and the server would read its gaps as deletions.
 */
export async function unpackInto(folder: string, zip: Uint8Array): Promise<number> {
  const files = readZip(zip)
  let staging: string | undefined
  try {
    await mkdir(folder, { recursive: true })
    await assertEmpty(folder)
    staging = await mkdtemp(join(folder, STAGING_PREFIX))
    const count = await writeTree(staging, files)
    await publish(staging, folder)
    return count
  } catch (cause) {
    if (cause instanceof BaseError) throw cause
    throw unknownError(`failed to unpack into folder: ${folder}`, cause)
  } finally {
    if (staging !== undefined) await rm(staging, { recursive: true, force: true })
  }
}
