import { execFile, spawn } from 'node:child_process'
import fs from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { promisify } from 'node:util'

export function getEnv(name: string): string | undefined {
  return process.env[name]
}

export type EmbeddedFile = Blob & { readonly name: string }

type BunGlobal = { embeddedFiles?: readonly EmbeddedFile[] }

export function embeddedFiles(): readonly EmbeddedFile[] {
  return (globalThis as { Bun?: BunGlobal }).Bun?.embeddedFiles ?? []
}

export function isCompiledBinary(): boolean {
  return __DIFYCTL_COMPILED__
}

export function env(): NodeJS.ProcessEnv {
  return process.env
}

export function argv(): readonly string[] {
  return process.argv.slice(2)
}

export function processExit(code: number): never {
  return process.exit(code)
}

export function io() {
  return {
    out: process.stdout,
    err: process.stderr,
    in: process.stdin,
    isOutTTY: Boolean(process.stdout.isTTY),
    isErrTTY: Boolean(process.stderr.isTTY),
  }
}

export function handle(sig: string, handler: () => void) {
  process.once(sig, handler)
}

export function unhandle(sig: string, handler: () => void) {
  process.off(sig, handler)
}

export function platform(): NodeJS.Platform {
  return process.platform
}

export function arch(): string {
  return process.arch
}

export function pid(): number {
  return Number(process.pid)
}

export function execPath(): string {
  return process.execPath
}

const NO_SUCH_PROCESS = 'ESRCH'

/** Any answer but "no such process" counts as running: it may belong to another user. */
export function isRunning(id: number): boolean {
  try {
    return process.kill(id, 0)
  } catch (err) {
    return (err as NodeJS.ErrnoException).code !== NO_SUCH_PROCESS
  }
}

export type RunFileOptions = Readonly<{
  env: NodeJS.ProcessEnv
  timeoutMs: number
  signal: AbortSignal
}>

const execFileAsync = promisify(execFile)

/** Runs `path` to completion; rejects unless it exits 0 within the timeout and before `signal`. */
export async function runFile(
  path: string,
  args: readonly string[],
  opts: RunFileOptions,
): Promise<void> {
  await execFileAsync(path, [...args], {
    env: opts.env,
    timeout: opts.timeoutMs,
    // The child may ignore SIGTERM, and execFile would then wait for it past the timeout.
    killSignal: 'SIGKILL',
    signal: opts.signal,
    windowsHide: true,
  })
}

/** Starts `path` in the background and returns at once; nothing waits on it or hears from it. */
export function spawnDetached(path: string, args: readonly string[]): void {
  const child = spawn(path, args, { detached: true, stdio: 'ignore', windowsHide: true })
  child.on('error', () => {})
  child.unref()
}

export type Platform = {
  id: () => NodeJS.Platform
  configDir: () => string
  atomicReplace: (src: string, dst: string) => void
}

export const SUBDIR = 'difyctl'
export const ENV_XDG_CONFIG_HOME = 'XDG_CONFIG_HOME'

const APP_DATA_VARS = ['APPDATA', 'LOCALAPPDATA'] as const

// The first of these that is set.
function appDataDir(): string {
  const dir = APP_DATA_VARS.map(getEnv).find((value) => value !== undefined && value !== '')
  if (dir === undefined)
    throw new Error(
      `cannot resolve ${APP_DATA_VARS.map((name) => `%${name}%`).join(' or ')} on Windows`,
    )
  return join(dir, SUBDIR)
}

type PlatformFactory = () => Platform

function posixAtomicReplace(src: string, dst: string): void {
  fs.renameSync(src, dst)
}

function win32AtomicReplace(src: string, dst: string): void {
  fs.renameSync(src, dst)
}

const platformImpls: Partial<Record<NodeJS.Platform, PlatformFactory>> = {
  linux: () => ({
    id: () => 'linux',
    configDir: () => {
      const xdg = getEnv(ENV_XDG_CONFIG_HOME)
      return xdg !== undefined && xdg !== ''
        ? join(xdg, SUBDIR)
        : join(homedir(), '.config', SUBDIR)
    },
    atomicReplace: posixAtomicReplace,
  }),
  darwin: () => ({
    id: () => 'darwin',
    configDir: () => join(homedir(), '.config', SUBDIR),
    atomicReplace: posixAtomicReplace,
  }),
  win32: () => ({
    id: () => 'win32',
    configDir: appDataDir,
    atomicReplace: win32AtomicReplace,
  }),
}

const defaultPlatformFactory: PlatformFactory = () => ({
  id: () => platform(),
  configDir: () => join(homedir(), '.config', SUBDIR),
  atomicReplace: posixAtomicReplace,
})

export function resolvePlatform(): Platform {
  return (platformImpls[platform()] ?? defaultPlatformFactory)()
}
