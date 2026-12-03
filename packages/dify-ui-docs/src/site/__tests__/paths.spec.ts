import { describe, expect, it } from 'vite-plus/test'
import { navigationEntries, sectionFirstEntries } from '../navigation'
import { isKnownInternalHref, markdownHref, prerenderPaths, sectionPath } from '../paths'

describe('site paths', () => {
  it('prerenders redirects, every page, its Markdown twin and the site files', () => {
    const paths = prerenderPaths()
    for (const entry of navigationEntries) {
      expect(paths).toContain(`/${entry.section}/${entry.slug}`)
      expect(paths).toContain(`/${entry.section}/${entry.slug}.md`)
    }
    for (const first of sectionFirstEntries) {
      expect(paths).toContain(sectionPath(first.section))
    }
    expect(paths).toEqual(
      expect.arrayContaining(['/', '/llms.txt', '/llms-full.txt', '/search-index.json']),
    )
  })

  it('accepts known paths with a hash and rejects unknown ones', () => {
    expect(isKnownInternalHref('/')).toBe(true)
    expect(isKnownInternalHref('/components')).toBe(true)
    expect(isKnownInternalHref('/components/button#api-reference')).toBe(true)
    expect(isKnownInternalHref('/components/missing')).toBe(false)
    expect(isKnownInternalHref('/unknown')).toBe(false)
  })

  it('rewrites internal page and redirect hrefs to Markdown twins', () => {
    expect(markdownHref('/')).toBe('/get-started/overview.md')
    expect(markdownHref('/components')).toBe('/components/alert.md')
    expect(markdownHref('/components/button#api-reference')).toBe(
      '/components/button.md#api-reference',
    )
    expect(markdownHref('/llms.txt')).toBe('/llms.txt')
  })
})
