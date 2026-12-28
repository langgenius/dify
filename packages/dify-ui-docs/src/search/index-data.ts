import type {
  StructuredData,
  StructuredDataContent,
} from 'fumadocs-core/mdx-plugins/remark-structure'
import type { AdvancedIndex } from 'fumadocs-core/search/server'

const templateHeadings = new Set([
  'usage-guidelines',
  'anatomy',
  'examples',
  'keyboard',
  'api-reference',
])

const englishWordSplitter = /[^\p{L}\p{M}\w'-]+/u
const edgePunctuation = /^['-]+|['-]+$/g
const combiningMarks = /[\u0300-\u036F]/g
const exampleProseTargetChars = 80

function cleanSearchText(text: string) {
  return text
    .replaceAll('`', '')
    .replaceAll(/\*\*([^*]+)\*\*/g, '$1')
    .replaceAll(/\s+/g, ' ')
    .trim()
}

function cleanTableRow(markdown: string) {
  const lines = markdown
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  const dataRow = lines.at(-1) ?? markdown
  return cleanSearchText(
    dataRow
      .replace(/^\||\|$/g, '')
      .split('|')
      .map((cell) => cell.trim())
      .filter(Boolean)
      .join(': '),
  )
}

function conciseSentences(text: string, maxChars: number) {
  if (text.length <= maxChars) return text
  const sentences = text.match(/[^.!?]+[.!?]+(?:\s+|$)/g) ?? []
  let result = ''
  for (const sentence of sentences) {
    const next = result ? `${result} ${sentence.trim()}` : sentence.trim()
    if (result && next.length > maxChars) break
    result = next
    if (result.length >= maxChars) break
  }
  const excerpt = result || text
  if (excerpt.length <= maxChars) return excerpt
  const boundary = excerpt.lastIndexOf(' ', maxChars)
  return excerpt.slice(0, boundary > 0 ? boundary : maxChars)
}

function shapeStructuredData(pageUrl: string, data: StructuredData): StructuredData {
  const isComponentPage = pageUrl.startsWith('/components/')
  const isApiPage = isComponentPage || pageUrl.startsWith('/utilities/')
  const isGuide = pageUrl.startsWith('/guides/')
  const headings = data.headings.filter(
    (heading) => heading.id !== 'keyboard' && !(isApiPage && templateHeadings.has(heading.id)),
  )

  const contents: StructuredDataContent[] = []
  for (const item of data.contents) {
    if (item.heading === 'keyboard') continue

    const isExampleSubsection =
      isComponentPage &&
      item.heading !== undefined &&
      !templateHeadings.has(item.heading) &&
      item.table === undefined

    let content = item.table ? cleanTableRow(item.content) : cleanSearchText(item.content)
    if (isExampleSubsection) content = conciseSentences(content, exampleProseTargetChars)
    if (content === '') continue

    // Guides are searched for concepts; keep short, targeted passages.
    // Component prose is grouped by section below to avoid flooding results.
    if (isGuide) {
      for (const sentence of content.split(/(?<=[.!?])\s+/)) {
        contents.push({ heading: item.heading, content: sentence })
      }
      continue
    }

    const previous = contents.at(-1)
    if (previous && previous.heading === item.heading && item.heading !== 'api-reference') {
      previous.content = `${previous.content} ${content}`
    } else {
      contents.push({ heading: item.heading, content })
    }
  }

  return { headings, contents }
}

/**
 * Matches ZBSearch's built-in English tokenizer for `content` while skipping
 * non-searched metadata fields (`page_id`, `type`, `url`, `breadcrumbs`).
 */
const contentOnlyEnglishTokenizer = {
  language: 'english',
  normalizationCache: new Map<string, string>(),
  tokenize(raw: string, _language?: string, prop?: string): string[] {
    if (typeof raw !== 'string') return [String(raw)]
    if (prop && prop !== 'content') return []
    const normalized = raw.toLowerCase().normalize('NFD').replace(combiningMarks, '')
    const tokens: string[] = []
    for (const part of normalized.split(englishWordSplitter)) {
      const token = part.replace(edgePunctuation, '')
      if (token) tokens.push(token)
    }
    return tokens
  },
}

function countSearchDocuments(indexes: readonly AdvancedIndex[]) {
  let count = 0
  for (const index of indexes) {
    count += 1
    if (
      index.description &&
      !index.structuredData.contents.some((item) => item.content === index.description)
    ) {
      count += 1
    }
    count += index.structuredData.headings.length + index.structuredData.contents.length
  }
  return count
}

export { contentOnlyEnglishTokenizer, countSearchDocuments, shapeStructuredData }
