import { globSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vite-plus/test'

const docsDir = path.resolve(import.meta.dirname, '../../..')

function coverageProblems(exports: string[], modules: string[]) {
  // The CSS entry is a stylesheet, not a component or utility API.
  const publicModules = new Set(
    exports.filter((entry) => entry !== './styles.css').map((entry) => entry.slice(2)),
  )
  const documented = new Set(modules)
  return [
    ...Array.from(publicModules)
      .filter((module) => !documented.has(module))
      .map((module) => `Missing docs for ${module}`),
    ...Array.from(documented)
      .filter((module) => !publicModules.has(module))
      .map((module) => `Docs reference removed export ${module}`),
  ]
}

describe('public export documentation', () => {
  it('documents every public API subpath and references only existing exports', () => {
    const manifest = JSON.parse(
      readFileSync(path.join(docsDir, '../dify-ui/package.json'), 'utf8'),
    ) as { exports: Record<string, unknown> }
    const files = globSync('**/index.mdx', { cwd: path.join(docsDir, 'content') })
    const modules = files.flatMap((file) => {
      const source = readFileSync(path.join(docsDir, 'content', file), 'utf8')
      return Array.from(
        source.matchAll(/^<ApiReference\s+module=["']([^"']+)["']/gm),
        (match) => match[1]!,
      )
    })
    const exports = Object.keys(manifest.exports)
    expect(coverageProblems(exports, modules)).toEqual([])
    const apiPages = files
      .filter((file) => /^(?:components|utilities)\//.test(file))
      .map((file) => file.split('/')[1]!)
    expect(coverageProblems(exports, apiPages)).toEqual([])
    expect(
      readFileSync(path.join(docsDir, 'content/get-started/installation/index.mdx'), 'utf8'),
    ).toContain('@langgenius/dify-ui/styles.css')
    expect(exports).toContain('./styles.css')
  })

  it('reports missing pages and obsolete API references', () => {
    expect(coverageProblems(['./button', './styles.css'], ['dialog'])).toEqual([
      'Missing docs for button',
      'Docs reference removed export dialog',
    ])
  })
})
