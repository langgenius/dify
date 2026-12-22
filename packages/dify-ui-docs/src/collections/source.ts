import { llms, loader } from 'fumadocs-core/source'
import { defineDocs } from 'fumadocs-mdx/macro'
import { z } from 'zod'

const frontmatter = z.strictObject({
  title: z.string().min(1),
  description: z.string().min(1),
})

export const docs = defineDocs({
  dir: 'content',
  docs: {
    files: ['**/index.mdx'],
    schema: frontmatter,
    async: true,
    postprocess: {
      includeProcessedMarkdown: {
        headingIds: false,
      },
    },
  },
  meta: {
    files: ['**/meta.json'],
  },
})

export const source = loader({
  baseUrl: '/',
  source: docs.toFumadocsSource(),
})

export const docsLlms = llms(source, {
  renderPage: async (page) => {
    const { docsComponents } = await import('../mdx/components')
    const rendered = source.getPage(page.slugs, { props: { components: docsComponents } }) ?? page
    const body = await rendered.data.getText('processed')
    return `# ${page.data.title}\n\n> ${page.data.description}\n\n${body.trim()}\n`
  },
})
