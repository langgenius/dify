import browserCollections from 'fumadocs-mdx:collections/browser'
import { docsComponents } from '../mdx/components'
import { DocsArticle } from '../ui/layout'

const pageContent = browserCollections.docs.createClientLoader({
  component(page) {
    const Body = page.default
    return (
      <DocsArticle
        title={page.frontmatter.title}
        description={page.frontmatter.description}
        toc={page.toc}
      >
        <Body components={docsComponents} />
      </DocsArticle>
    )
  },
})

export { pageContent }
