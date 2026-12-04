import assert from 'node:assert/strict'
import { globSync, readFileSync } from 'node:fs'
import path from 'node:path'

const root = path.resolve(import.meta.dirname, '..')
const content = path.join(root, 'content')
const dist = path.join(root, 'dist/client')
const read = (file) => readFileSync(path.join(dist, file), 'utf8')
const pages = globSync('*/**/index.mdx', { cwd: content }).map((file) =>
  file.replace(/\/index\.mdx$/, ''),
)
assert.ok(pages.length > 0, 'No documentation pages found')
const sections = new Set(pages.map((page) => page.split('/')[0]))

const llms = read('llms.txt')
const full = read('llms-full.txt')
assert.match(llms, /^# Dify UI\s*$/m, 'Invalid llms.txt heading')
const search = JSON.parse(read('search-index.json'))
assert.ok(search && typeof search === 'object' && !Array.isArray(search), 'Invalid search index')
assert.ok(
  Array.isArray(search.internalDocumentIDStore?.internalIdToId),
  'Missing search document IDs',
)
const searchIds = new Set(search.internalDocumentIDStore.internalIdToId)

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

for (const section of ['', ...sections]) {
  const html = read(section ? `${section}.html` : 'index.html')
  assert.match(html, /<meta name="robots" content="noindex"/, `/${section}: redirect is indexable`)
  assert.doesNotMatch(html, /<link[^>]*rel="canonical"/, `/${section}: redirect has a canonical`)
  const target = html.match(
    /<meta\s[^>]*http-equiv="refresh"[^>]*content="0;\s*url=\/([^"]+)"/i,
  )?.[1]
  assert.ok(target && pages.includes(target), `/${section}: invalid redirect target ${target}`)
}

const notFound = read('404.html')
assert.match(notFound, /<title>Page not found · Dify UI<\/title>/)
assert.match(notFound, /<meta name="robots" content="noindex"/)
assert.doesNotMatch(notFound, /<link[^>]*rel="canonical"/)
assert.doesNotMatch(notFound, /<meta[^>]*property="og:url"/)
assert.doesNotMatch(read('sitemap.xml'), /<loc>[^<]*\/404\/?<\/loc>/)
assert.ok(!searchIds.has('/404'), '404 page must not be indexed')
console.log(`Verified static output for ${pages.length} documentation pages`)
