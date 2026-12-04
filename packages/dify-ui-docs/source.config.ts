import path from 'node:path'
import { applyMdxPreset, defineCollections } from 'fumadocs-mdx/config'
import { z } from 'zod'
import { remarkDocs } from './src/pipeline/remark-docs'

const contentDir = path.resolve('content')

const frontmatter = z.strictObject({
  title: z.string().min(1),
  description: z.string().min(1),
})

export const markdown = defineCollections({
  type: 'doc',
  dir: 'content',
  files: ['**/page.mdx'],
  schema: frontmatter,
  dynamic: true,
  postprocess: { includeProcessedMarkdown: { headingIds: false, output: 'string' } },
  mdxOptions: applyMdxPreset({
    rehypeCodeOptions: false,
    remarkImageOptions: false,
    remarkPlugins: (plugins) => [[remarkDocs, { contentDir, output: 'markdown' }], ...plugins],
  }),
})
