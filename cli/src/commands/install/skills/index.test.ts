import type { TestWorld } from '@test/fixtures/kernel'
import { mkdir, readFile } from 'node:fs/promises'
import { join, sep } from 'node:path'
import { testContext } from '@test/fixtures/kernel'
import { afterEach, expect, it, vi } from 'vite-plus/test'
import { commands } from '@/plugins/commands'

const worlds: TestWorld[] = []
afterEach(async () => {
  for (const w of worlds.splice(0)) await w.stop()
})

it('writes the difyctl skill into the given skills root', async () => {
  const seed = await testContext({ login: false })
  worlds.push(seed)
  const dir = join(seed.dir, 'target')
  const argv = ['install', 'skills', dir]
  const w = await testContext({ login: false, argv, reuseDirOf: seed })
  worlds.push(w)
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  const body = JSON.parse(w.io.outBuf()) as { wrote: string[] }
  expect(body.wrote).toContain(join(dir, 'difyctl', 'SKILL.md'))
  expect(await readFile(join(dir, 'difyctl', 'SKILL.md'), 'utf8')).toContain('name: difyctl')
})

it.each([
  ['~/.claude/skills', 'home', '.claude/skills'],
  [`~${sep}skills`, 'home', 'skills'],
  ['~', 'home', ''],
  ['./~/skills', 'project', '~/skills'],
])('resolves a literal %s install destination', async (dir, root, subpath) => {
  const w = await testContext({ login: false, argv: ['install', 'skills', dir] })
  worlds.push(w)
  const homeDir = join(w.dir, 'home')
  const workDir = join(w.dir, 'project')
  await mkdir(workDir)
  const cwd = process.cwd()
  vi.stubEnv('HOME', homeDir)
  vi.stubEnv('USERPROFILE', homeDir)
  try {
    process.chdir(workDir)
    expect(await (await w.ctx.get(commands)).run()).toBe(0)
    const body = JSON.parse(w.io.outBuf()) as { wrote: string[] }
    const destinationRoot = root === 'home' ? homeDir : process.cwd()
    const skillPath = join(destinationRoot, subpath, 'difyctl', 'SKILL.md')
    expect(body.wrote).toContain(skillPath)
    expect(await readFile(skillPath, 'utf8')).toContain('name: difyctl')
  } finally {
    process.chdir(cwd)
    vi.unstubAllEnvs()
  }
})
