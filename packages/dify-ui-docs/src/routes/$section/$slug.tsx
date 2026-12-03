import { createFileRoute } from '@tanstack/react-router'
import { pageContent } from '../../collections/page-content'
import { findNavigationEntry, isSectionId } from '../../site/navigation'
import { contentPath } from '../../site/paths'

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
  }),
  component: DocPage,
})

function DocPage() {
  const { path } = Route.useLoaderData()
  return pageContent.useContent(path)
}
