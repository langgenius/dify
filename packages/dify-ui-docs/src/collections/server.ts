import type { NavigationEntry } from '../site/navigation'
import { createFromSource } from 'fumadocs-core/search/server'
import { loader } from 'fumadocs-core/source'
import { markdown } from 'fumadocs-mdx:collections/dynamic'
import { docs } from 'fumadocs-mdx:collections/server'
import { llmsFull, llmsIndex, pageMarkdown } from '../pipeline/llms'
import { navigation, navigationEntries } from '../site/navigation'
import { contentPath, markdownPath } from '../site/paths'

const source = loader({
  source: docs.toFumadocsSource(),
  baseUrl: '/',
  slugs: (_file, next) => next().filter((slug) => slug !== 'page'),
})

const markdownByPath = new Map(markdown.map((entry) => [entry.info.path, entry]))

async function readMarkdownPage(entry: NavigationEntry) {
  const document = markdownByPath.get(contentPath(entry))
  if (!document) throw new Error(`No processed Markdown for ${contentPath(entry)}`)
  return {
    title: document.title,
    description: document.description,
    markdownUrl: markdownPath(entry),
    body: await document.getText('processed'),
  }
}

async function renderPageMarkdown(entry: NavigationEntry) {
  return pageMarkdown(await readMarkdownPage(entry))
}

async function readLlmsSections() {
  return Promise.all(
    navigation.map(async (section) => ({
      title: section.title,
      pages: await Promise.all(
        navigationEntries.filter((entry) => entry.section === section.id).map(readMarkdownPage),
      ),
    })),
  )
}

async function renderLlmsIndex() {
  return llmsIndex(await readLlmsSections())
}

async function renderLlmsFull() {
  return llmsFull(await readLlmsSections())
}

const search = createFromSource(source, {
  buildIndex: (page) => ({
    id: page.url,
    url: page.url,
    title: page.data.title,
    description: page.data.description,
    structuredData: { headings: page.data.structuredData.headings, contents: [] },
  }),
})

export { renderLlmsFull, renderLlmsIndex, renderPageMarkdown, search }
