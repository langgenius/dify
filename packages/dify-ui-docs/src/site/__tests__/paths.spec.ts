import path from 'node:path'
import { loader } from 'fumadocs-core/source'
import { describe, expect, it } from 'vite-plus/test'
import { readContentSource } from '../../pipeline/content-source'
import { createNavigation } from '../navigation-model'
import { createPaths, renderRedirects, sectionPath } from '../paths'

const source = readContentSource(path.resolve(import.meta.dirname, '../../../content'))
const navigation = createNavigation(source)
const { navigationEntries, sectionFirstEntries } = navigation
const { isKnownInternalHref, markdownHref, prerenderPaths } = createPaths(navigation)

describe('site paths', () => {
  it('includes every loader page exactly once in the navigation tree', () => {
    expect(navigationEntries.map((entry) => `/${entry.section}/${entry.slug}`).sort()).toEqual(
      source
        .getPages()
        .map((page) => page.url)
        .sort(),
    )
  })

  it('follows meta ordering and frontmatter titles rather than file names', () => {
    const content = loader({
      baseUrl: '/',
      source: {
        files: [
          { type: 'meta', path: 'meta.json', data: { pages: ['guide'] } },
          { type: 'meta', path: 'guide/meta.json', data: { title: 'Guide', pages: ['z', 'a'] } },
          { type: 'page', path: 'guide/a/index.mdx', data: { title: 'Alpha' } },
          { type: 'page', path: 'guide/z/index.mdx', data: { title: 'Renamed' } },
        ],
      },
    })
    const result = createNavigation(content)
    expect(result.navigationEntries).toEqual([
      { section: 'guide', sectionTitle: 'Guide', slug: 'z', title: 'Renamed' },
      { section: 'guide', sectionTitle: 'Guide', slug: 'a', title: 'Alpha' },
    ])
    expect(result.defaultEntry).toBe(result.navigationEntries[0])
  })

  it('prerenders every page, its Markdown twin and the site files, but not redirects', () => {
    const paths = prerenderPaths()
    for (const entry of navigationEntries) {
      expect(paths).toContain(`/${entry.section}/${entry.slug}`)
      expect(paths).toContain(`/${entry.section}/${entry.slug}.md`)
    }
    for (const first of sectionFirstEntries) {
      expect(paths).not.toContain(sectionPath(first.section))
    }
    expect(paths).not.toContain('/')
    expect(paths).toEqual(
      expect.arrayContaining(['/llms.txt', '/llms-full.txt', '/search-index.json']),
    )
  })

  it('redirects the root and every section to its first page', () => {
    const lines = renderRedirects(navigation).trim().split('\n')
    expect(lines[0]).toBe(
      `/ /${navigation.defaultEntry.section}/${navigation.defaultEntry.slug} 302`,
    )
    for (const first of sectionFirstEntries) {
      expect(lines).toContain(`/${first.section} /${first.section}/${first.slug} 302`)
      expect(lines).toContain(`/${first.section}/ /${first.section}/${first.slug} 302`)
    }
  })

  it('accepts known paths with a hash and rejects unknown ones', () => {
    expect(isKnownInternalHref('/')).toBe(true)
    expect(isKnownInternalHref('/components')).toBe(true)
    expect(isKnownInternalHref('/components/button#api-reference')).toBe(true)
    expect(isKnownInternalHref('/components/missing')).toBe(false)
    expect(isKnownInternalHref('/unknown')).toBe(false)
  })

  it('rewrites internal page and redirect hrefs to Markdown twins', () => {
    const { defaultEntry } = navigation
    expect(markdownHref('/')).toBe(`/${defaultEntry.section}/${defaultEntry.slug}.md`)
    for (const first of sectionFirstEntries) {
      expect(markdownHref(`/${first.section}`)).toBe(`/${first.section}/${first.slug}.md`)
    }
    expect(markdownHref('/components/button#api-reference')).toBe(
      '/components/button.md#api-reference',
    )
    expect(markdownHref('/llms.txt')).toBe('/llms.txt')
  })
})
