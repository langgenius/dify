import type { FileHandle } from 'node:fs/promises'
import type { Installer } from './upgrade'
import { createHash } from 'node:crypto'
import { open, readdir, rename, rm, stat } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { pid, platform } from '@/sys'

const STAGE_PREFIX = '.difyctl.upgrade.'
const OLD_PREFIX = '.difyctl.old.'
const PERMISSION_BITS = 0o777
const NOT_WRITABLE_HINT = 'run the upgrade with sudo, or reinstall difyctl into a folder you own'

type Swap = Readonly<{
  suffix: string
  commit: (staged: string, target: string) => Promise<void>
}>

const posixSwap: Swap = {
  suffix: '',
  commit: (staged, target) => rename(staged, target),
}

// A running .exe cannot be replaced, but it can be renamed aside; the old copy is
// removed by sweepOld on a later run, once nothing runs it.
const windowsSwap: Swap = {
  suffix: '.exe',
  commit: async (staged, target) => {
    const old = join(dirname(target), `${OLD_PREFIX}${pid()}.exe`)
    await rename(target, old)
    try {
      await rename(staged, target)
    } catch (err) {
      await rename(old, target)
      throw err
    }
  },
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

export function installer(target: string): Installer {
  const { suffix, commit } = swap()
  return {
    stage: async (bytes) => {
      const file = join(dirname(target), `${STAGE_PREFIX}${pid()}${suffix}`)
      const mode = (await stat(target)).mode & PERMISSION_BITS
      const handle = await openStaged(file, mode).catch(async (err: unknown) => {
        await bytes.cancel()
        throw err
      })
      const hash = createHash('sha256')
      try {
        for await (const chunk of bytes) {
          hash.update(chunk)
          await handle.write(chunk)
        }
        // open() applies the umask; the swap must keep the installed binary's mode.
        await handle.chmod(mode)
      } catch (err) {
        await handle.close()
        await rm(file, { force: true })
        throw err
      }
      await handle.close()
      return { file, sha256: hash.digest('hex') }
    },
    commit: async (file) => {
      try {
        await commit(file, target)
      } catch (cause) {
        throw new BaseError({
          code: ErrorCode.UpgradeUnavailable,
          message: `cannot replace ${target}`,
          hint: NOT_WRITABLE_HINT,
          cause,
        })
      }
    },
    discard: (file) => rm(file, { force: true }),
  }
}

// Best effort: an old copy another difyctl still runs stays until a later run.
export async function sweepOld(target: string): Promise<void> {
  const dir = dirname(target)
  const names = await readdir(dir).catch(() => [])
  await Promise.all(
    names
      .filter((name) => name.startsWith(OLD_PREFIX))
      .map((name) => rm(join(dir, name), { force: true }).catch(() => {})),
  )
}
