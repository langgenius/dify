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

// Vite evaluates its config before the MDX macro can run. Load only metadata here
// and let the same Fumadocs loader resolve slugs and page-tree ordering.
function readContentSource(contentDir: string) {
  const files: StaticSource['files'] = globSync('**/index.mdx', { cwd: contentDir }).map(
    (file) => ({
      type: 'page',
      path: file,
      data: pageSchema.parse(frontmatter(readFileSync(path.join(contentDir, file), 'utf8')).data),
    }),
  )
  for (const file of globSync('**/meta.json', { cwd: contentDir })) {
    files.push({
      type: 'meta',
      path: file,
      data: metaSchema.parse(JSON.parse(readFileSync(path.join(contentDir, file), 'utf8'))),
    })
  }
  return loader({ baseUrl: '/', source: { files } })
}

export { readContentSource }
