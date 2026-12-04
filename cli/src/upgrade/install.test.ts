import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { chmod, copyFile, mkdtemp, readdir, readFile, rm, stat, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { ErrorCode } from '@/errors/codes'
import { installer, sweepOld } from './install'

const sys = vi.hoisted(() => ({ platform: process.platform }))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  platform: () => sys.platform,
}))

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

beforeEach(async () => {
  sys.platform = process.platform
  dir = await mkdtemp(join(tmpdir(), 'difyctl-install-'))
  target = join(dir, isWindows ? 'difyctl.exe' : 'difyctl')
  await writeFile(target, 'old build')
  await chmod(target, 0o755)
})

afterEach(async () => {
  await chmod(dir, 0o755)
  await rm(dir, { recursive: true, force: true })
})

describe('stage', () => {
  it('writes the bytes beside the binary and reports their sha256', async () => {
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    expect(staged.file.startsWith(join(dir, '.difyctl.upgrade.'))).toBe(true)
    expect(await readFile(staged.file, 'utf8')).toBe(NEW_BYTES)
    expect(staged.sha256).toBe(createHash('sha256').update(NEW_BYTES).digest('hex'))
  })

  it.skipIf(isWindows)('keeps the installed mode', async () => {
    await chmod(target, 0o750)
    const staged = await installer(target).stage(streamOf(NEW_BYTES))
    expect((await stat(staged.file)).mode & 0o777).toBe(0o750)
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
    expect(await readdir(dir)).toEqual([isWindows ? 'difyctl.exe' : 'difyctl'])
  })
})

describe('commit and discard', () => {
  it('renames the staged file over the binary', async () => {
    const install = installer(target)
    const staged = await install.stage(streamOf(NEW_BYTES))
    await install.commit(staged.file)
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
    await expect(stat(staged.file)).rejects.toThrow()
  })

  it('discard removes the staged file and leaves the binary', async () => {
    const install = installer(target)
    const staged = await install.stage(streamOf(NEW_BYTES))
    await install.discard(staged.file)
    expect(await readdir(dir)).toHaveLength(1)
    expect(await readFile(target, 'utf8')).toBe('old build')
  })
})

describe('the Windows swap', () => {
  beforeEach(() => {
    sys.platform = 'win32'
  })

  it('moves the old binary aside, then puts the new one in place', async () => {
    const install = installer(target)
    const staged = await install.stage(streamOf(NEW_BYTES))
    expect(staged.file.endsWith('.exe')).toBe(true)
    await install.commit(staged.file)
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
    const old = (await readdir(dir)).filter((name) => name.startsWith('.difyctl.old.'))
    expect(old).toHaveLength(1)
    expect(await readFile(join(dir, old[0] as string), 'utf8')).toBe('old build')
  })

  it('puts the old binary back when the second rename fails', async () => {
    await expect(installer(target).commit(join(dir, 'missing.exe'))).rejects.toMatchObject({
      code: ErrorCode.UpgradeUnavailable,
    })
    expect(await readFile(target, 'utf8')).toBe('old build')
    expect(await readdir(dir)).toHaveLength(1)
  })

  it('sweepOld removes old copies and nothing else', async () => {
    await writeFile(join(dir, '.difyctl.old.123.exe'), 'leftover')
    await sweepOld(target)
    expect(await readdir(dir)).toHaveLength(1)
  })
})

it.runIf(isWindows)('swaps the exe while a copy of it is running', async () => {
  await copyFile(process.execPath, target)
  const child = spawn(target, ['-e', 'setTimeout(() => {}, 3000)'])
  const exited = new Promise((resolve) => child.once('exit', resolve))
  try {
    const install = installer(target)
    const staged = await install.stage(streamOf(NEW_BYTES))
    await install.commit(staged.file)
    expect(await readFile(target, 'utf8')).toBe(NEW_BYTES)
  } finally {
    child.kill()
    await exited
  }
})
