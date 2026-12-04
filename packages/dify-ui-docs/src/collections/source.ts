import { loader } from 'fumadocs-core/source'
import { defineDocs } from 'fumadocs-mdx/macro'
import { z } from 'zod'

const frontmatter = z.strictObject({
  title: z.string().min(1),
  description: z.string().min(1),
})

export const docs = defineDocs({
  dir: 'content',
  docs: {
    files: ['**/page.mdx'],
    schema: frontmatter,
    async: true,
  },
  meta: {
    files: ['**/meta.json'],
  },
})

const rawSource = docs.toFumadocsSource()

export const source = loader({
  baseUrl: '/',
  source: {
    ...rawSource,
    files: rawSource.files.map((file) =>
      file.type === 'page' ? { ...file, path: file.path.replace(/\/page\.mdx$/, '.mdx') } : file,
    ),
  },
})
