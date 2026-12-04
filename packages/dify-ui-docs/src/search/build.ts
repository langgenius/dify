import type { RichText, RichTextInline } from '../data/rich-text'
import type { NavigationEntry } from '../site/navigation'
import type { SearchIndex, SearchRecord } from './types'
import fs from 'node:fs'
import path from 'node:path'
import { docsLlms } from '../collections/source'
import { loadModuleAttributes } from '../pipeline/api/dify-attributes'
import { extractApiReference } from '../pipeline/api/extract'
import { navigationEntries } from '../site/navigation'
import { contentPath, markdownPath, pagePath } from '../site/paths'
import { parseMarkdownPage } from './markdown'

const apiReferenceHeading = 'API reference'

function inlinePlainText(nodes: RichTextInline[]): string {
  return nodes
    .map((node) => ('value' in node ? node.value : inlinePlainText(node.children)))
    .join('')
}

function richPlainText(text: RichText) {
  return text.map(inlinePlainText).join(' ')
}

function mdxProse(source: string) {
  return source
    .replace(/^---\n[\s\S]*?\n---\n/, '')
    .split('\n')
    .filter((line) => !/^\s*(?:<|\{|import |export )/.test(line))
    .join('\n')
}

async function readPageMarkdown(entry: NavigationEntry, source: string) {
  try {
    const response = await docsLlms.serve(markdownPath(entry))
    if (!response) throw new Error(`No processed Markdown for ${markdownPath(entry)}`)
    return parseMarkdownPage(await response.text())
  } catch (error) {
    console.warn(`[search] ${pagePath(entry)}: indexing the MDX source instead.`, error)
    return parseMarkdownPage(mdxProse(source))
  }
}

async function readApiParts(entry: NavigationEntry, module: string, directory: string) {
  try {
    return await extractApiReference(module, (await loadModuleAttributes(directory)).attributes)
  } catch (error) {
    console.warn(`[search] ${pagePath(entry)}: skipping the API reference.`, error)
    return []
  }
}

async function buildSearchIndex(contentDir = path.resolve('content')): Promise<SearchIndex> {
  const index: SearchIndex = { pages: [], records: [] }
  for (const entry of navigationEntries) {
    const file = path.join(contentDir, contentPath(entry))
    const source = fs.readFileSync(file, 'utf8')
    const module = /<ApiReference\s+module="([a-z0-9-]+)"/.exec(source)?.[1]
    const markdown = await readPageMarkdown(entry, source)
    const description = /^description:(.*)$/m.exec(source)?.[1]?.trim() ?? ''
    const page =
      index.pages.push({
        url: pagePath(entry),
        title: entry.title,
        section: entry.sectionTitle,
        description,
      }) - 1
    const record = (fields: Omit<SearchRecord, 'page' | 'inherited'> & { inherited?: boolean }) =>
      index.records.push({ page, inherited: false, ...fields })

    const intro = markdown.intro.startsWith(description)
      ? markdown.intro.slice(description.length).trim()
      : markdown.intro
    record({ kind: 'page', title: entry.title, anchor: '', parents: [], text: intro })

    let inApiReference = false
    for (const heading of markdown.sections) {
      if (heading.depth === 2) inApiReference = heading.title === apiReferenceHeading
      if (module && inApiReference && heading.depth === 3) continue
      record({
        kind: 'heading',
        title: heading.title,
        anchor: heading.id,
        parents: heading.parents,
        text: heading.text,
      })
    }

    if (!module) continue
    for (const part of await readApiParts(entry, module, path.dirname(file))) {
      record({
        kind: 'part',
        title: part.name,
        anchor: part.name.toLowerCase(),
        parents: [],
        text: richPlainText(part.description),
      })
      for (const prop of part.props) {
        record({
          kind: 'prop',
          title: prop.name,
          anchor: `${part.name}-${prop.name}`.toLowerCase(),
          parents: [part.name],
          text: richPlainText(prop.description),
        })
      }
      for (const prop of part.inherited?.props ?? []) {
        record({
          kind: 'prop',
          title: prop.name,
          anchor: `${part.name}-${prop.name}`.toLowerCase(),
          parents: [part.name],
          text: '',
          inherited: true,
        })
      }
    }
  }
  return index
}

export { buildSearchIndex }
