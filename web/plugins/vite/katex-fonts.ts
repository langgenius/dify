import type { Plugin } from 'vite'

const KATEX_CSS_RE = /\/katex\/dist\/[^/?]+\.css(?:\?|$)/
const LEGACY_FONT_SOURCE_RE = /,\s*url\([^)]+\)\s*format\((["'])(?:woff|truetype)\1\)/g

/** Removes the fonts that KaTeX lists after WOFF2 for older browsers. */
export const removeLegacyFontSources = (css: string) => css.replace(LEGACY_FONT_SOURCE_RE, '')

/**
 * Every browser we support reads WOFF2, so the other formats would only make the build larger. This
 * runs before Vite turns the font URLs into files.
 */
export function katexFontsPlugin(): Plugin {
  return {
    name: 'dify-katex-fonts',
    apply: 'build',
    enforce: 'pre',
    transform: {
      filter: { id: KATEX_CSS_RE },
      handler: (css) => ({ code: removeLegacyFontSources(css), map: null }),
    },
  }
}
