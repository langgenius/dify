import type { SkillSource } from './source'
import { mkdir, mkdtemp, rename, rm, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { SKILL_NAME } from './source'

export async function installSkill(root: string, source: SkillSource): Promise<string[]> {
  await mkdir(root, { recursive: true })
  const target = join(root, SKILL_NAME)
  const staging = await mkdtemp(join(root, `.${SKILL_NAME}-`))
  try {
    const files = await Promise.all(
      source.paths.map(async (path) => ({ path, file: await source.read(path) })),
    )
    const wrote: string[] = []
    for (const { path, file } of files) {
      const abs = join(staging, path)
      await mkdir(dirname(abs), { recursive: true })
      await writeFile(abs, file.bytes, { mode: file.mode })
      wrote.push(join(target, path))
    }
    await rm(target, { recursive: true, force: true })
    await rename(staging, target)
    return wrote
  } catch (error) {
    await rm(staging, { recursive: true, force: true })
    throw error
  }
}
