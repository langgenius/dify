import { describe, expect, it } from 'vite-plus/test'
import { navigationEntries } from '../navigation'
import { isKnownInternalHref, prerenderPaths } from '../paths'

describe('site paths', () => {
  it('prerenders every page, its Markdown twin and the site files', () => {
    const paths = prerenderPaths()
    for (const entry of navigationEntries) {
      expect(paths).toContain(`/${entry.section}/${entry.slug}`)
      expect(paths).toContain(`/${entry.section}/${entry.slug}.md`)
    }
    expect(paths).toEqual(
      expect.arrayContaining(['/', '/llms.txt', '/llms-full.txt', '/search-index.json']),
    )
  })

  it('accepts known paths with a hash and rejects unknown ones', () => {
    expect(isKnownInternalHref('/components/button#api-reference')).toBe(true)
    expect(isKnownInternalHref('/components/missing')).toBe(false)
  })
})
