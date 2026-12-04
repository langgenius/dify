import { llms, loader } from 'fumadocs-core/source'
import { defineDocs } from 'fumadocs-mdx/macro'
import { z } from 'zod'
import { docsComponents } from '../mdx/components'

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

const rawSource = docs.toFumadocsSource()

const normalizedSource: typeof rawSource = {
  ...rawSource,
  files: rawSource.files.map((file) =>
    file.type === 'page' ? { ...file, path: file.path.replace(/\/page\.mdx$/, '.mdx') } : file,
  ),
}

export const source = loader({
  baseUrl: '/',
  source: normalizedSource,
  pageTree: {
    sort: {
      by: 'name',
    },
  },
})

export const docsLlms = llms(source, {
  renderPage: async (page) => {
    const rendered = source.getPage(page.slugs, { props: { components: docsComponents } }) ?? page
    const body = await rendered.data.getText('processed')
    return `# ${page.data.title}\n\n> ${page.data.description}\n\n${body.trim()}\n`
  },
})
