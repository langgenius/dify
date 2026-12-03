import { createFileRoute } from '@tanstack/react-router'
import { pageContent } from '../../collections/page-content'
import { findNavigationEntry, isSectionId } from '../../site/navigation'
import { contentPath, markdownPath } from '../../site/paths'

export const Route = createFileRoute('/$section/$slug')({
  params: {
    parse: ({ section, slug }) =>
      isSectionId(section) && findNavigationEntry(section, slug) ? { section, slug } : false,
    stringify: ({ section, slug }) => ({ section, slug }),
  },
  loader: async ({ params }) => {
    const entry = findNavigationEntry(params.section, params.slug)
    if (!entry) throw new Error(`${params.section}/${params.slug} is not a documentation page`)
    const page = await pageContent.preload(contentPath(entry))
    return {
      path: contentPath(entry),
      markdownHref: markdownPath(entry),
      title: page.frontmatter.title,
      description: page.frontmatter.description,
    }
  },
  head: ({ loaderData }) => ({
    meta: loaderData
      ? [
          { title: `${loaderData.title} · Dify UI` },
          { name: 'description', content: loaderData.description },
        ]
      : [],
    links: loaderData
      ? [{ rel: 'alternate', type: 'text/markdown', href: loaderData.markdownHref }]
      : [],
  }),
  component: DocPage,
})

function DocPage() {
  const { path } = Route.useLoaderData()
  return pageContent.useContent(path)
}
