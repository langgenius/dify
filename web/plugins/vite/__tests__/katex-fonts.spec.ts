// @vitest-environment node

import fs from 'node:fs'
import { createRequire } from 'node:module'
import { removeLegacyFontSources } from '../katex-fonts'

it('keeps only the WOFF2 source of every KaTeX font', () => {
  const file = createRequire(import.meta.url).resolve('katex/dist/katex.min.css')
  const source = fs.readFileSync(file, 'utf8')
  const fontCount = source.match(/@font-face/g)!.length

  const css = removeLegacyFontSources(source)

  expect(css.match(/src:url\([^)]+\.woff2\) format\("woff2"\)\}/g)).toHaveLength(fontCount)
  expect(css).not.toMatch(/\.(?:woff|ttf)\)/)
  expect(css.replace(/@font-face\{[^}]*\}/g, '')).toBe(source.replace(/@font-face\{[^}]*\}/g, ''))
})
