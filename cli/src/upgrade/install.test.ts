import type { FileHandle } from 'node:fs/promises'
import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  chmod,
  copyFile,
  mkdtemp,
  open,
  readdir,
  readFile,
  rm,
  stat,
  unlink,
  writeFile,
} from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { basename, join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { ErrorCode } from '@/errors/codes'
import { installer } from './install'

const sys = vi.hoisted(() => ({ platform: process.platform }))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  platform: () => sys.platform,
}))

const disk = vi.hoisted(() => ({
  rmFails: false,
  closeFails: false,
  // How many times a rename of each file is refused.
  held: {} as Record<string, number>,
  renamed: [] as string[],
}))
vi.mock('node:fs/promises', async (importOriginal) => {
  const real = await importOriginal<typeof import('node:fs/promises')>()
  const busy = () => Object.assign(new Error('EBUSY: resource busy or locked'), { code: 'EBUSY' })
  return {
    ...real,
    open: async (...args: Parameters<typeof real.open>) => {
      const handle = await real.open(...args)
      if (!disk.closeFails) return handle
      const close = handle.close.bind(handle)
      return Object.assign(handle, {
        close: async () => {
          await close()
          throw new Error('EIO: i/o error, close')
        },
      })
    },
    rm: async (...args: Parameters<typeof real.rm>) => {
      if (disk.rmFails) throw busy()
      return real.rm(...args)
    },
    rename: async (...args: Parameters<typeof real.rename>) => {
      const from = String(args[0])
      disk.renamed.push(from)
      if (disk.renamed.filter((name) => name === from).length <= (disk.held[from] ?? 0))
        throw busy()
      return real.rename(...args)
    },
  }
})

const isWindows = process.platform === 'win32'
const NEW_BYTES = 'new build'

let dir: string
let target: string

function streamOf(text: string): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(text))
      controller.close()
    },
  })
}

// The staged file of this process, on the platform the test runs as.
function stagedFile(): string {
  return join(dir, `.difyctl.upgrade.${process.pid}${sys.platform === 'win32' ? '.exe' : ''}`)
}

beforeEach(async () => {
  sys.platform = process.platform
  dir = await mkdtemp(join(tmpdir(), 'difyctl-install-'))
  target = join(dir, isWindows ? 'difyctl.exe' : 'difyctl')
  await writeFile(target, 'old build')
  await chmod(target, 0o755)
})

afterEach(async () => {
  Object.assign(disk, { rmFails: false, closeFails: false, held: {}, renamed: [] })
  await chmod(dir, 0o755)
  await rm(dir, { recursive: true, force: true })
})

describe('stage', () => {
  it('writes the bytes beside the binary and reports their sha256', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    expect(await readFile(stagedFile(), 'utf8')).toBe(NEW_BYTES)
    expect(staged.sha256).toBe(createHash('sha256').update(NEW_BYTES).digest('hex'))
  })

  it('writes the whole chunk when the system takes it in pieces', async () => {
    const probe = await open(target, 'r')
    const proto = Object.getPrototypeOf(probe) as FileHandle
    await probe.close()
    const write = proto.write as (bytes: Uint8Array, ...rest: number[]) => unknown
    const spy = vi.spyOn(proto, 'write').mockImplementation(function (
      this: FileHandle,
      bytes: Uint8Array,
      offset = 0,
    ) {
      return write.call(this, bytes, offset, 1)
    } as never)
    try {
      await installer(target).stage(streamOf(NEW_BYTES))
      expect(await readFile(stagedFile(), 'utf8')).toBe(NEW_BYTES)
    } finally {
      spy.mockRestore()
    }
  })

  it.skipIf(isWindows)('keeps the installed mode', async () => {
    await chmod(target, 0o750)
    await installer(target).stage(streamOf(NEW_BYTES))
    expect((await stat(stagedFile())).mode & 0o777).toBe(0o750)
  })

  it.skipIf(isWindows)('fails with upgrade_unavailable in a read-only folder', async () => {
    await chmod(dir, 0o555)
    await expect(installer(target).stage(streamOf(NEW_BYTES))).rejects.toMatchObject({
      code: ErrorCode.UpgradeUnavailable,
    })
  })

  it('removes the partial file when the download breaks', async () => {
    const broken = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('part'))
        controller.error(new Error('connection reset'))
      },
    })
    await expect(installer(target).stage(broken)).rejects.toThrow('connection reset')
    expect(await readdir(dir)).toEqual([basename(target)])
  })

  it('reports the broken download, not the partial file it cannot remove', async () => {
    const broken = new ReadableStream<Uint8Array>({
      start: (controller) => controller.error(new Error('connection reset')),
    })
    disk.rmFails = true
    await expect(installer(target).stage(broken)).rejects.toThrow('connection reset')
  })

  it('stages nothing when the file cannot be closed', async () => {
    disk.closeFails = true
    await expect(installer(target).stage(streamOf(NEW_BYTES))).rejects.toThrow('EIO')
    expect(await readdir(dir)).toEqual([basename(target)])
  })

  it('reports the broken download, not the partial file it cannot close', async () => {
    const broken = new ReadableStream<Uint8Array>({
      start: (controller) => controller.error(new Error('connection reset')),
    })
    disk.closeFails = true
    await expect(installer(target).stage(broken)).rejects.toThrow('connection reset')
    expect(await readdir(dir)).toEqual([basename(target)])
  })
})

describe('disposing a staged build', () => {
  it('removes it', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    await staged[Symbol.asyncDispose]()
    expect(await readdir(dir)).toEqual([basename(target)])
  })

  it('leaves an installed one alone', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    await staged.install()
    await staged[Symbol.asyncDispose]()
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
  })

  it('does not fail when the file cannot be removed', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    disk.rmFails = true
    await expect(staged[Symbol.asyncDispose]()).resolves.toBeUndefined()
  })
})

describe('files a killed upgrade left behind', () => {
  const dead = 2 ** 31 - 1 // above every system's highest pid
  const running = process.ppid

  async function filesAfterStage(platform: NodeJS.Platform, names: readonly string[]) {
    sys.platform = platform
    for (const name of names) await writeFile(join(dir, name), 'leftover')
    await installer(target).stage(streamOf(NEW_BYTES))
    return readdir(dir)
  }

  it.each<[NodeJS.Platform, string[]]>([
    ['linux', [`.difyctl.upgrade.${dead}`]],
    ['win32', [`.difyctl.upgrade.${dead}.exe`, `.difyctl.old.${dead}.exe`]],
  ])('go with the next install on %s', async (platform, names) => {
    const files = await filesAfterStage(platform, names)
    expect(files.filter((name) => names.includes(name))).toEqual([])
  })

  it.each<[string, NodeJS.Platform, string]>([
    ['the partial file of an upgrade still running', 'linux', `.difyctl.upgrade.${running}`],
    ['a file that only starts like one', 'linux', `.difyctl.upgrade.${dead}.notes`],
    ['an aside copy no POSIX upgrade makes', 'linux', `.difyctl.old.${dead}.exe`],
    ['a file that only starts like one', 'win32', '.difyctl.old.notes'],
  ])('keeps %s on %s', async (_what, platform, name) => {
    expect(await filesAfterStage(platform, [name])).toContain(name)
  })
})

describe('the Windows swap', () => {
  const aside = () => join(dir, `.difyctl.old.${process.pid}.exe`)

  beforeEach(() => {
    sys.platform = 'win32'
  })

  it('moves the old binary aside, then puts the new one in place', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    await staged.install()
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
    const old = (await readdir(dir)).filter((name) => name.startsWith('.difyctl.old.'))
    expect(old).toHaveLength(1)
    expect(await readFile(join(dir, old[0] as string), 'utf8')).toBe('old build')
  })

  it('waits for a new exe another program holds, with the old one in place', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    disk.held = { [stagedFile()]: 2 }
    await staged.install()
    const refused = [target, stagedFile(), aside()]
    expect(disk.renamed).toEqual([...refused, ...refused, target, stagedFile()])
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
  })

  it('waits to put the old binary back when that is held too', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    disk.held = { [stagedFile()]: 1, [aside()]: 2 }
    await staged.install()
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
  })

  it('says where the old binary is when it cannot be put back', async () => {
    let now = 0
    const clock = vi.spyOn(Date, 'now').mockImplementation(() => (now += 1_000))
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    disk.held = { [stagedFile()]: Infinity, [aside()]: Infinity }
    try {
      await expect(staged.install()).rejects.toMatchObject({
        code: ErrorCode.UpgradeUnavailable,
        hint: expect.stringContaining(aside()),
      })
    } finally {
      clock.mockRestore()
    }
    expect(await readFile(aside(), 'utf8')).toBe('old build')
  })

  it('names the cause and puts the old binary back when the second rename fails', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    await unlink(stagedFile())
    await expect(staged.install()).rejects.toMatchObject({
      code: ErrorCode.UpgradeUnavailable,
      message: expect.stringContaining('ENOENT'),
    })
    expect(await readFile(target, 'utf8')).toBe('old build')
    expect(await readdir(dir)).toHaveLength(1)
  })
})

// libuv's UV_FS_O_EXLOCK: open without sharing, as a program that blocks deletion does.
const OPEN_UNSHARED = 0x10000000

it.runIf(isWindows)('swaps once a real unshared handle on the new exe closes', async () => {
  const staged = await installer(target).stage(streamOf(NEW_BYTES))
  const holder = await open(stagedFile(), OPEN_UNSHARED)
  const released = new Promise((resolve) => setTimeout(resolve, 500)).then(() => holder.close())
  await expect(unlink(stagedFile())).rejects.toMatchObject({ code: 'EBUSY' })
  await staged.install()
  await released
  expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
})

it.runIf(isWindows)('swaps the exe while a copy of it is running', async () => {
  await copyFile(process.execPath, target)
  const child = spawn(target, ['-e', 'setTimeout(() => {}, 3000)'])
  const exited = new Promise((resolve) => child.once('exit', resolve))
  try {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    await staged.install()
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
  } finally {
    child.kill()
    await exited
  }
})
