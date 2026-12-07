import type { StaticSource } from 'fumadocs-core/source'
import { globSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { frontmatter } from 'fumadocs-core/content/md/frontmatter'
import { loader } from 'fumadocs-core/source'
import { z } from 'zod'

const pageSchema = z.object({ title: z.string(), description: z.string() })
const metaSchema = z.object({
  title: z.string(),
  description: z.string().optional(),
  pages: z.array(z.string()),
})

type ReadContentSourceOptions = {
  excludeSections?: ReadonlySet<string>
}

function sectionOf(relativeFile: string) {
  const normalized = relativeFile.split(path.sep).join('/')
  const slashIndex = normalized.indexOf('/')
  return slashIndex === -1 ? null : normalized.slice(0, slashIndex)
}

// Vite evaluates its config before the MDX macro can run. Load only metadata here
// and let the same Fumadocs loader resolve slugs and page-tree ordering.
function readContentSource(contentDir: string, options: ReadContentSourceOptions = {}) {
  const excluded = options.excludeSections
  const files: StaticSource['files'] = globSync('**/index.mdx', { cwd: contentDir })
    .filter((file) => {
      const section = sectionOf(file)
      return !excluded || !section || !excluded.has(section)
    })
    .map((file) => ({
      type: 'page',
      path: file,
      data: pageSchema.parse(frontmatter(readFileSync(path.join(contentDir, file), 'utf8')).data),
    }))
  for (const file of globSync('**/meta.json', { cwd: contentDir })) {
    const section = sectionOf(file)
    if (excluded && section && excluded.has(section)) continue
    const data = metaSchema.parse(JSON.parse(readFileSync(path.join(contentDir, file), 'utf8')))
    files.push({
      type: 'meta',
      path: file,
      data:
        !section && excluded
          ? { ...data, pages: data.pages.filter((entry) => !excluded.has(entry)) }
          : data,
    })
  }
  return loader({ baseUrl: '/', source: { files } })
}

export { readContentSource }
