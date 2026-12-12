import assert from 'node:assert/strict'
import { existsSync, globSync, readFileSync } from 'node:fs'
import path from 'node:path'

type SearchIndexPayload = {
  internalDocumentIDStore?: {
    internalIdToId?: unknown
  }
}

const root = path.resolve(import.meta.dirname, '..')
const content = path.join(root, 'content')
const dist = path.join(root, 'dist/client')
const read = (file: string): string => readFileSync(path.join(dist, file), 'utf8')
const pages = globSync('*/**/index.mdx', { cwd: content }).map((file) =>
  file.replace(/\/index\.mdx$/, ''),
)
assert.ok(pages.length > 0, 'No documentation pages found')
const sections = new Set(
  pages.map((page) => {
    const [section] = page.split('/')
    assert.ok(section, `${page}: missing section`)
    return section
  }),
)

const llms = read('llms.txt')
const full = read('llms-full.txt')
assert.match(llms, /^# Dify UI\s*$/m, 'Invalid llms.txt heading')
const search: unknown = JSON.parse(read('search-index.json'))
assert.ok(search && typeof search === 'object' && !Array.isArray(search), 'Invalid search index')
const internalIdToId = (search as SearchIndexPayload).internalDocumentIDStore?.internalIdToId
assert.ok(Array.isArray(internalIdToId), 'Missing search document IDs')
const searchIds = new Set<unknown>(internalIdToId)

for (const page of pages) {
  const html = read(`${page}.html`)
  const article = html.match(/<article\b[^>]*>([\s\S]*?)<\/article>/)?.[1]
  assert.ok(article, `${page}: missing article`)
  assert.match(article, /<h1\b[^>]*>[^<]+<\/h1>/, `${page}: missing h1`)
  assert.match(
    article.replace(/<header\b[^>]*>[\s\S]*?<\/header>/, ''),
    /<(?:p|h2|pre|ul|ol|table)\b/,
    `${page}: missing article body`,
  )

  const markdown = read(`${page}.md`)
  assert.match(markdown, /^# .+$/m, `${page}: missing Markdown title`)
  // JSX examples are legitimate inside code fences or inline code, not in rendered prose.
  const prose = markdown
    .replace(/^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*$/gm, '')
    .replace(/`+[^`\n]*`+/g, '')
  assert.doesNotMatch(prose, /<\/?[A-Z][\w.]*(?=[\s/>])/, `${page}: unrendered JSX`)
  assert.ok(llms.includes(`](/${page}.md)`), `${page}: missing llms.txt link`)
  assert.ok(full.includes(markdown.trim()), `${page}: missing llms-full.txt content`)
  assert.ok(searchIds.has(`/${page}`), `${page}: missing search entry`)
}

const redirects = new Map<string, string>(
  read('_redirects')
    .trim()
    .split('\n')
    .map((line): [string, string] => {
      const [from, to, status] = line.split(' ')
      assert.ok(from && to, `Invalid redirect line: ${line}`)
      assert.equal(status, '302', `${from}: redirect must be 302`)
      return [from, to]
    }),
)
for (const section of ['', ...sections]) {
  const target = redirects.get(`/${section}`)
  if (section) assert.equal(redirects.get(`/${section}/`), target, `/${section}/: missing redirect`)
  assert.ok(
    target && pages.includes(target.slice(1)),
    `/${section}: invalid redirect target ${target}`,
  )
  assert.ok(!existsSync(path.join(dist, section ? `${section}.html` : 'index.html')))
}

const notFound = read('404.html')
assert.match(notFound, /<title>Page not found · Dify UI<\/title>/)
assert.match(notFound, /<meta name="robots" content="noindex"/)
assert.doesNotMatch(notFound, /<link[^>]*rel="canonical"/)
assert.doesNotMatch(notFound, /<meta[^>]*property="og:url"/)
assert.doesNotMatch(read('sitemap.xml'), /<loc>[^<]*\/404\/?<\/loc>/)
assert.ok(!searchIds.has('/404'), '404 page must not be indexed')

const timelineRules = globSync('assets/*.css', { cwd: dist }).flatMap(
  (file) => read(file).match(/[^{}]*\{[^{}]*animation-timeline:[^{}]*\}/g) ?? [],
)
assert.ok(timelineRules.length > 0, 'Missing scroll-driven animation rules')
for (const rule of timelineRules) {
  assert.doesNotMatch(
    rule,
    /animation(?:-duration)?:[^;}]*\b0m?s\b/,
    `Scroll timeline with 0s: ${rule}`,
  )
}

console.log(`Verified static output for ${pages.length} documentation pages`)
