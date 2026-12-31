import type { RunFileOptions } from '@/sys'
import { existsSync } from 'node:fs'
import { afterEach, beforeEach, expect, it, vi } from 'vite-plus/test'
import { ENV } from '@/plugins/env'
import { probe } from './probe'

type Started = Readonly<{ file: string; args: readonly string[]; opts: RunFileOptions }>

const fake = vi.hoisted(() => ({ started: [] as unknown[], fails: false }))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  runFile: async (file: string, args: readonly string[], opts: RunFileOptions) => {
    fake.started.push({
      file,
      args,
      opts,
      dirExisted: existsSync(String(opts.env.DIFY_CONFIG_DIR)),
    })
    if (fake.fails) throw new Error('exit 1')
  },
}))

const disk = vi.hoisted(() => ({ rmFails: false }))
vi.mock('node:fs/promises', async (importOriginal) => {
  const real = await importOriginal<typeof import('node:fs/promises')>()
  return {
    ...real,
    rm: async (...args: Parameters<typeof real.rm>) => {
      await real.rm(...args)
      if (disk.rmFails) throw new Error('EBUSY')
    },
  }
})

const FILE = '/bin/.difyctl.upgrade.1'
const REAL_CONFIG_DIR = '/home/me/.config/difyctl'
const { signal } = new AbortController()

beforeEach(() => {
  Object.assign(fake, { started: [], fails: false })
  disk.rmFails = false
  vi.stubEnv(ENV.Server, 'https://dify.example')
  vi.stubEnv(ENV.Token, 'dfoa_env')
  vi.stubEnv(ENV.WorkspaceId, 'ws-1')
  vi.stubEnv(ENV.ConfigDir, REAL_CONFIG_DIR)
})

afterEach(() => {
  vi.unstubAllEnvs()
})

it('starts the file once without a login, the real config dir or its own update check', async () => {
  await probe(FILE, signal)
  expect(fake.started).toEqual([expect.objectContaining({ file: FILE, args: ['version'] })])
  const { opts } = fake.started[0] as Started
  expect(opts.signal).toBe(signal)
  for (const name of [ENV.Server, ENV.Token, ENV.WorkspaceId])
    expect(opts.env).not.toHaveProperty(name)
  expect(opts.env[ENV.ConfigDir]).not.toBe(REAL_CONFIG_DIR)
  expect(opts.env[ENV.NoUpdateNotifier]).toBeTruthy()
  expect(fake.started[0]).toMatchObject({ dirExisted: true })
  expect(existsSync(opts.env[ENV.ConfigDir] as string)).toBe(false)
})

it('passes although its temp folder cannot be removed', async () => {
  disk.rmFails = true
  await expect(probe(FILE, signal)).resolves.toBeUndefined()
})

it('reports why the file did not start, not the temp folder it cannot remove', async () => {
  fake.fails = true
  disk.rmFails = true
  await expect(probe(FILE, signal)).rejects.toThrow('exit 1')
})
