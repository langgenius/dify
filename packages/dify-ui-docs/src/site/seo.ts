const defaultSiteUrl = 'https://ui.langgenius.app'

const siteName = 'Dify UI'

const siteDescription =
  "The design system of Dify's frontend: React primitives built on Base UI, design tokens and Tailwind CSS styles."

const notFoundDescription = 'The requested Dify UI documentation page could not be found.'

const ogImagePath = '/og-image.png'
const ogImageType = 'image/png'
const ogImageWidth = '1200'
const ogImageHeight = '630'
const ogImageAlt =
  'Dify UI — React primitives built on Base UI, design tokens and Tailwind CSS styles.'

function normalizeSiteUrl(raw: string | undefined): string {
  const trimmed = raw?.trim()
  if (!trimmed) return defaultSiteUrl
  const candidate = /^[a-z][a-z\d+.-]*:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`
  const parsed = new URL(candidate)
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error(`Invalid site URL protocol "${parsed.protocol}" in "${trimmed}"`)
  }
  const pathname = parsed.pathname.replace(/\/+$/, '')
  return `${parsed.origin}${pathname}`
}

function readViteSiteUrl(): string | undefined {
  // Keep direct `import.meta.env.VITE_SITE_URL` access so Vite's static env/define
  // replacement can inline the resolved origin into client and SSR bundles.
  if (typeof import.meta.env === 'undefined') return undefined
  const value: unknown = import.meta.env.VITE_SITE_URL
  return typeof value === 'string' ? value : undefined
}

function resolveSiteUrl(override?: string): string {
  if (override !== undefined) return normalizeSiteUrl(override)
  const viteSiteUrl = readViteSiteUrl()
  if (viteSiteUrl) return normalizeSiteUrl(viteSiteUrl)
  const env = typeof process !== 'undefined' ? process.env : undefined
  return normalizeSiteUrl(env?.SITE_URL ?? env?.VITE_SITE_URL)
}

/**
 * Canonical origin of the deployed documentation site (no trailing slash).
 *
 * Override at build time with `SITE_URL` or `VITE_SITE_URL`
 * (for example `SITE_URL=https://ui.langgenius.app vp build`), or update `defaultSiteUrl` above.
 */
const siteUrl = resolveSiteUrl()

function formatPageTitle(title: string): string {
  return `${title} · ${siteName}`
}

const notFoundTitle = formatPageTitle('Page not found')

function absoluteUrl(pathname: string, origin = siteUrl): string {
  const normalizedOrigin = normalizeSiteUrl(origin)
  const normalizedPath = pathname.startsWith('/') ? pathname : `/${pathname}`
  return normalizedPath === '/' ? `${normalizedOrigin}/` : `${normalizedOrigin}${normalizedPath}`
}

function renderRobotsTxt(origin = siteUrl): string {
  return [
    'User-agent: *',
    'Allow: /',
    '',
    `Sitemap: ${absoluteUrl('/sitemap.xml', origin)}`,
    '',
  ].join('\n')
}

function rootHeadMeta(isNotFound: boolean, origin = siteUrl) {
  const title = isNotFound ? notFoundTitle : siteName
  const description = isNotFound ? notFoundDescription : siteDescription
  const ogImageUrl = absoluteUrl(ogImagePath, origin)

  return [
    { charSet: 'utf-8' },
    { name: 'viewport', content: 'width=device-width, initial-scale=1' },
    { name: 'color-scheme', content: 'light dark' },
    { title },
    { name: 'description', content: description },
    ...(isNotFound ? [{ name: 'robots', content: 'noindex' }] : []),
    { property: 'og:site_name', content: siteName },
    { property: 'og:type', content: 'website' },
    { property: 'og:title', content: title },
    { property: 'og:description', content: description },
    ...(isNotFound ? [] : [{ property: 'og:url', content: absoluteUrl('/', origin) }]),
    { property: 'og:image', content: ogImageUrl },
    { property: 'og:image:type', content: ogImageType },
    { property: 'og:image:width', content: ogImageWidth },
    { property: 'og:image:height', content: ogImageHeight },
    { property: 'og:image:alt', content: ogImageAlt },
    { name: 'twitter:card', content: 'summary_large_image' },
    { name: 'twitter:title', content: title },
    { name: 'twitter:description', content: description },
    { name: 'twitter:image', content: ogImageUrl },
    { name: 'twitter:image:alt', content: ogImageAlt },
  ]
}

function docPageHead(
  {
    title,
    description,
    pathname,
    markdownHref,
  }: {
    title: string
    description: string
    pathname: string
    markdownHref: string
  },
  origin = siteUrl,
) {
  const pageTitle = formatPageTitle(title)
  const pageDescription = description || siteDescription
  const canonicalUrl = absoluteUrl(pathname, origin)

  return {
    meta: [
      { title: pageTitle },
      { name: 'description', content: pageDescription },
      { property: 'og:type', content: 'article' },
      { property: 'og:title', content: pageTitle },
      { property: 'og:description', content: pageDescription },
      { property: 'og:url', content: canonicalUrl },
      { name: 'twitter:title', content: pageTitle },
      { name: 'twitter:description', content: pageDescription },
    ],
    links: [
      { rel: 'canonical', href: canonicalUrl },
      { rel: 'alternate', type: 'text/markdown', href: markdownHref },
    ],
  }
}

export {
  absoluteUrl,
  docPageHead,
  formatPageTitle,
  renderRobotsTxt,
  resolveSiteUrl,
  rootHeadMeta,
  siteName,
  siteUrl,
}
