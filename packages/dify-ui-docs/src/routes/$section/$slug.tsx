import { createFileRoute } from '@tanstack/react-router'
import * as React from 'react'
import { docs } from '../../collections/source'
import { docsComponents } from '../../mdx/components'
import { findNavigationEntry, isSectionId } from '../../site/navigation'
import { contentPath, markdownPath, pagePath } from '../../site/paths'
import { docPageHead } from '../../site/seo'
import { DocsArticle } from '../../ui/layout'

export const Route = createFileRoute('/$section/$slug')({
  params: {
    parse: ({ section, slug }) =>
      isSectionId(section) && findNavigationEntry(section, slug) ? { section, slug } : false,
    stringify: ({ section, slug }) => ({ section, slug }),
  },
  loader: async ({ params }) => {
    const entry = findNavigationEntry(params.section, params.slug)
    if (!entry) throw new Error(`${params.section}/${params.slug} is not a documentation page`)
    const path = contentPath(entry)
    const page = docs.getPage(path)
    if (!page) throw new Error(`Unknown documentation page: ${path}`)
    await page.preload()
    return {
      path,
      pathname: pagePath(entry),
      markdownHref: markdownPath(entry),
      title: page.title,
      description: page.description,
    }
  },
  head: ({ loaderData }) => (loaderData ? docPageHead(loaderData) : {}),
  component: DocPage,
})

function DocContent({ path }: { path: string }) {
  const page = docs.getPage(path)
  if (!page) throw new Error(`Unknown documentation page: ${path}`)
  const { toc } = React.use(page.load())
  const Body = page.body
  return (
    <DocsArticle title={page.title} description={page.description} toc={toc}>
      <Body components={docsComponents} />
    </DocsArticle>
  )
}

function DocPage() {
  const { path } = Route.useLoaderData()
  return (
    <React.Suspense>
      <DocContent path={path} />
    </React.Suspense>
  )
}
