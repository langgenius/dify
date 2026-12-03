import path from 'node:path'
import { rehypeCodeFromHighlighter } from 'fumadocs-core/mdx-plugins/rehype-code.core'
import { applyMdxPreset, defineCollections, defineConfig, defineDocs } from 'fumadocs-mdx/config'
import { z } from 'zod'
import { docsHighlighter } from './src/pipeline/highlighter'
import { remarkDocs } from './src/pipeline/remark-docs'

const contentDir = path.resolve('content')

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

export default defineConfig({
  mdxOptions: {
    rehypeCodeOptions: false,
    remarkImageOptions: false,
    remarkPlugins: (plugins) => [[remarkDocs, { contentDir, output: 'page' }], ...plugins],
    rehypePlugins: (plugins) => [
      [rehypeCodeFromHighlighter, docsHighlighter, { icon: false }],
      ...plugins,
    ],
  },
})
