import type { FileHandle } from 'node:fs/promises'
import type { Installer } from './upgrade'
import { createHash } from 'node:crypto'
import { open, readdir, rename, rm, stat } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { BaseError, isBaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { errorMessage } from '@/errors/message'
import { isRunning, pid, platform } from '@/sys'
import { probe } from './probe'

const STAGE_PREFIX = '.difyctl.upgrade.'
const OLD_PREFIX = '.difyctl.old.'
const PERMISSION_BITS = 0o777
const NOT_WRITABLE_HINT = 'run the upgrade with sudo, or reinstall difyctl into a folder you own'

type Swap = Readonly<{
  suffix: string
  // The files an upgrade can leave behind here; the group is the pid that made them.
  leftover: RegExp
  commit: (staged: string, target: string) => Promise<void>
}>

const posixSwap: Swap = {
  suffix: '',
  leftover: /^\.difyctl\.upgrade\.(\d+)$/,
  commit: (staged, target) => rename(staged, target),
}

const HELD_CODES: readonly string[] = ['EBUSY', 'EPERM', 'EACCES']
const HELD_WAIT_MS = 5_000
const HELD_POLL_MS = 100

// Windows refuses to rename a file while another program, such as a virus scanner
// looking at a new .exe, holds it without sharing deletion; that ends in moments.
async function onceFree(swapFiles: () => Promise<void>): Promise<void> {
  const deadline = Date.now() + HELD_WAIT_MS
  for (;;) {
    try {
      return await swapFiles()
    } catch (err) {
      const held = HELD_CODES.includes((err as NodeJS.ErrnoException).code ?? '')
      if (!held || Date.now() >= deadline) throw err
    }
    await sleep(HELD_POLL_MS)
  }
}

// Without this rename there is no `target` at all, so it gets a wait of its own.
async function putBack(old: string, target: string): Promise<void> {
  try {
    await onceFree(() => rename(old, target))
  } catch (cause) {
    throw new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: `cannot put ${target} back: ${errorMessage(cause)}`,
      hint: `the installed difyctl is now ${old}; rename it to ${target}`,
      cause,
    })
  }
}

// A running .exe cannot be replaced, but it can be renamed aside; the old copy is
// removed by a later install, once nothing runs it. Each try that fails puts it back
// before the next, so `target` is there between tries.
const windowsSwap: Swap = {
  suffix: '.exe',
  leftover: /^\.difyctl\.(?:upgrade|old)\.(\d+)\.exe$/,
  commit: (staged, target) =>
    onceFree(async () => {
      const old = join(dirname(target), `${OLD_PREFIX}${pid()}.exe`)
      await rename(target, old)
      try {
        await rename(staged, target)
      } catch (err) {
        await putBack(old, target)
        throw err
      }
    }),
}

const SWAPS: Partial<Record<NodeJS.Platform, Swap>> = { win32: windowsSwap }

function swap(): Swap {
  return SWAPS[platform()] ?? posixSwap
}

async function openStaged(file: string, mode: number): Promise<FileHandle> {
  try {
    return await open(file, 'w', mode)
  } catch (cause) {
    throw new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: `cannot write to ${dirname(file)}`,
      hint: NOT_WRITABLE_HINT,
      cause,
    })
  }
}

// Best effort: Windows can hold a file a moment longer. What stays goes with a later
// install's sweep, so it never replaces this run's own result or error.
async function discard(file: string): Promise<void> {
  await rm(file, { force: true }).catch(() => {})
}

// A file whose upgrade still runs is left to that upgrade.
async function sweep(dir: string, leftover: RegExp): Promise<void> {
  const names = await readdir(dir).catch(() => [])
  await Promise.all(
    names
      .filter((name) => {
        const owner = leftover.exec(name)?.[1]
        return owner !== undefined && !isRunning(Number(owner))
      })
      .map((name) => discard(join(dir, name))),
  )
}

async function write(
  handle: FileHandle,
  bytes: AsyncIterable<Uint8Array>,
  mode: number,
): Promise<string> {
  const hash = createHash('sha256')
  for await (const chunk of bytes) {
    hash.update(chunk)
    await handle.writeFile(chunk)
  }
  // open() applies the umask; the swap must keep the installed binary's mode.
  await handle.chmod(mode)
  return hash.digest('hex')
}

export function installer(target: string): Installer {
  const { suffix, leftover, commit } = swap()

  async function replace(file: string): Promise<void> {
    try {
      await commit(file, target)
    } catch (cause) {
      if (isBaseError(cause)) throw cause
      throw new BaseError({
        code: ErrorCode.UpgradeUnavailable,
        message: `cannot replace ${target}: ${errorMessage(cause)}`,
        hint: NOT_WRITABLE_HINT,
        cause,
      })
    }
  }

  return {
    stage: async (bytes) => {
      await sweep(dirname(target), leftover)
      const file = join(dirname(target), `${STAGE_PREFIX}${pid()}${suffix}`)
      const mode = (await stat(target)).mode & PERMISSION_BITS
      const handle = await openStaged(file, mode)
      try {
        const sha256 = await write(handle, bytes, mode)
        await handle.close()
        return {
          sha256,
          check: (signal) => probe(file, signal),
          install: () => replace(file),
          [Symbol.asyncDispose]: () => discard(file),
        }
      } catch (err) {
        await handle.close().catch(() => {})
        await discard(file)
        throw err
      }
    },
  }
}
