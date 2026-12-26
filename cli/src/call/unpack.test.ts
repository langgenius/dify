import { mkdtempSync, readdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { strToU8, zipSync } from 'fflate'
import { expect, it, vi } from 'vite-plus/test'
import { unpackInto } from '@/call/unpack'

const disk = vi.hoisted(() => ({ failOn: '', stuck: '' }))

vi.mock('node:fs/promises', async (importOriginal) => {
  const real = await importOriginal<typeof import('node:fs/promises')>()
  return {
    ...real,
    rename: async (from: string, to: string) => {
      if (disk.failOn !== '' && to.endsWith(disk.failOn)) throw new Error('disk error')
      if (disk.stuck !== '' && from.endsWith(disk.stuck)) throw new Error('disk error')
      await real.rename(from, to)
    },
  }
})

const ZIP = zipSync({ 'a.txt': strToU8('a'), 'b.txt': strToU8('b'), 'c.txt': strToU8('c') })

it('takes back the files already moved when a later one cannot be', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'difyctl-unpack-'))

  disk.failOn = join(folder, 'b.txt')
  await expect(unpackInto(folder, ZIP)).rejects.toMatchObject({
    message: `failed to unpack into folder: ${folder}`,
  })
  expect(readdirSync(folder)).toEqual([])

  disk.failOn = ''
  expect(await unpackInto(folder, ZIP)).toBe(3)
  expect(readdirSync(folder).sort()).toEqual(['a.txt', 'b.txt', 'c.txt'])
})

it('names the files it could not take back', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'difyctl-unpack-'))

  disk.failOn = join(folder, 'c.txt')
  disk.stuck = join(folder, 'a.txt')
  await expect(unpackInto(folder, ZIP)).rejects.toMatchObject({
    message: `failed to unpack, and part of the app is still in ${folder}: a.txt`,
  })
  expect(readdirSync(folder)).toEqual(['a.txt'])

  disk.failOn = ''
  disk.stuck = ''
})
