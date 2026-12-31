import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { homedir, tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vite-plus/test'
import { env, isRunning, resolvePlatform, runFile, SUBDIR } from './index'

describe('isRunning', () => {
  it('knows a live process from a pid nothing has', () => {
    expect(isRunning(process.pid)).toBe(true)
    expect(isRunning(2 ** 31 - 1)).toBe(false)
  })
})

describe('runFile', () => {
  const NEVER = new AbortController().signal
  const node = (script: string, timeoutMs: number, signal = NEVER) =>
    runFile(process.execPath, ['-e', script], { env: env(), timeoutMs, signal })

  // Windows has no SIGTERM to ignore.
  it.skipIf(process.platform === 'win32')(
    'fails a child that ignores SIGTERM and exits 0 after the timeout',
    async () => {
      const stubborn = "process.on('SIGTERM', () => {}); setTimeout(() => process.exit(0), 1500)"
      await expect(node(stubborn, 750)).rejects.toMatchObject({ signal: 'SIGKILL' })
    },
  )

  it('ends the child when the signal aborts', async () => {
    const run = new AbortController()
    const child = node('setTimeout(() => {}, 4000)', 30_000, run.signal)
    run.abort()
    await expect(child).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('resolvePlatform', () => {
  it('id matches process.platform', () => {
    expect(resolvePlatform().id()).toBe(process.platform)
  })

  it.runIf(process.platform === 'win32')(
    'configDir ends with the difyctl subdir on Windows',
    () => {
      expect(resolvePlatform().configDir()).toMatch(/difyctl$/)
    },
  )

  it.skipIf(process.platform === 'win32')(
    'configDir ends with the difyctl subdir under ~/.config on POSIX',
    () => {
      expect(resolvePlatform().configDir()).toBe(join(homedir(), '.config', SUBDIR))
    },
  )

  it('atomicReplace is a function', () => {
    expect(resolvePlatform().atomicReplace).toBeTypeOf('function')
  })
})

describe('atomicReplace', () => {
  let dir: string

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), 'difyctl-replace-'))
  })

  afterEach(() => {
    rmSync(dir, { recursive: true, force: true })
  })

  it('replaces an existing file with the new contents', () => {
    const source = join(dir, 'settings.tmp')
    const target = join(dir, 'settings.yaml')
    writeFileSync(source, 'new settings')
    writeFileSync(target, 'old settings')

    resolvePlatform().atomicReplace(source, target)

    expect(readFileSync(target, 'utf8')).toBe('new settings')
    expect(existsSync(source)).toBe(false)
  })

  it('creates the destination when no previous file exists', () => {
    const source = join(dir, 'settings.tmp')
    const target = join(dir, 'settings.yaml')
    writeFileSync(source, 'new settings')

    resolvePlatform().atomicReplace(source, target)

    expect(readFileSync(target, 'utf8')).toBe('new settings')
    expect(existsSync(source)).toBe(false)
  })

  it('preserves the existing file when the replacement source is missing', () => {
    const source = join(dir, 'missing.tmp')
    const target = join(dir, 'settings.yaml')
    writeFileSync(target, 'old settings')

    expect(() => resolvePlatform().atomicReplace(source, target)).toThrow()
    expect(readFileSync(target, 'utf8')).toBe('old settings')
  })
})
