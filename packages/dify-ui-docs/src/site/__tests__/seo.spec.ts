import { describe, expect, it } from 'vite-plus/test'
import {
  absoluteUrl,
  docPageHead,
  formatPageTitle,
  renderRobotsTxt,
  resolveSiteUrl,
  rootHeadMeta,
  siteName,
} from '../seo'

describe('site SEO helpers', () => {
  it('normalizes configured origins and falls back to the default origin', () => {
    expect(resolveSiteUrl('')).toBe('https://ui.langgenius.app')
    expect(resolveSiteUrl('  https://docs.dify.ai///  ')).toBe('https://docs.dify.ai')
    expect(resolveSiteUrl('ui.example.com/')).toBe('https://ui.example.com')
    expect(resolveSiteUrl('https://docs.example.com/ui/')).toBe('https://docs.example.com/ui')
    expect(() => resolveSiteUrl('ftp://ui.langgenius.app')).toThrow(/Invalid site URL protocol/)
  })

  it('builds absolute URLs without duplicate slashes', () => {
    expect(absoluteUrl('/', 'https://ui.langgenius.app/')).toBe('https://ui.langgenius.app/')
    expect(absoluteUrl('/components/button', 'https://ui.langgenius.app/')).toBe(
      'https://ui.langgenius.app/components/button',
    )
    expect(absoluteUrl('og-image.png', 'https://docs.example.com/ui/')).toBe(
      'https://docs.example.com/ui/og-image.png',
    )
  })

  it('renders robots.txt using the configured sitemap origin', () => {
    expect(renderRobotsTxt('https://ui.langgenius.app')).toBe(
      'User-agent: *\nAllow: /\n\nSitemap: https://ui.langgenius.app/sitemap.xml\n',
    )
    expect(renderRobotsTxt('https://design.dify.ai/')).toContain(
      'Sitemap: https://design.dify.ai/sitemap.xml',
    )
  })

  it('emits full Open Graph and Twitter Card defaults on the root route', () => {
    const meta = rootHeadMeta(false, 'https://ui.langgenius.app')
    expect(meta).toEqual(
      expect.arrayContaining([
        { title: siteName },
        { property: 'og:site_name', content: siteName },
        { property: 'og:type', content: 'website' },
        { property: 'og:title', content: siteName },
        { property: 'og:url', content: 'https://ui.langgenius.app/' },
        { property: 'og:image', content: 'https://ui.langgenius.app/og-image.png' },
        { property: 'og:image:width', content: '1200' },
        { property: 'og:image:height', content: '630' },
        { name: 'twitter:card', content: 'summary_large_image' },
        { name: 'twitter:image', content: 'https://ui.langgenius.app/og-image.png' },
      ]),
    )
    expect(meta.some((entry) => 'name' in entry && entry.name === 'robots')).toBe(false)
  })

  it('sets the 404 title, noindex and omits og:url on not-found routes', () => {
    const meta = rootHeadMeta(true, 'https://ui.langgenius.app')
    expect(meta).toEqual(
      expect.arrayContaining([
        { title: 'Page not found · Dify UI' },
        { name: 'robots', content: 'noindex' },
        { property: 'og:title', content: 'Page not found · Dify UI' },
        { name: 'twitter:title', content: 'Page not found · Dify UI' },
      ]),
    )
    expect(meta.some((entry) => 'property' in entry && entry.property === 'og:url')).toBe(false)
  })

  it('emits absolute canonical and page-level social metadata for doc pages', () => {
    const head = docPageHead(
      {
        title: 'Button',
        description: 'A button that triggers an action.',
        pathname: '/components/button',
        markdownHref: '/components/button.md',
      },
      'https://ui.langgenius.app',
    )
    expect(head.meta).toEqual(
      expect.arrayContaining([
        { title: formatPageTitle('Button') },
        { name: 'description', content: 'A button that triggers an action.' },
        { property: 'og:type', content: 'article' },
        { property: 'og:title', content: 'Button · Dify UI' },
        { property: 'og:description', content: 'A button that triggers an action.' },
        { property: 'og:url', content: 'https://ui.langgenius.app/components/button' },
        { name: 'twitter:title', content: 'Button · Dify UI' },
        { name: 'twitter:description', content: 'A button that triggers an action.' },
      ]),
    )
    expect(head.links).toEqual([
      { rel: 'canonical', href: 'https://ui.langgenius.app/components/button' },
      { rel: 'alternate', type: 'text/markdown', href: '/components/button.md' },
    ])
  })
})
