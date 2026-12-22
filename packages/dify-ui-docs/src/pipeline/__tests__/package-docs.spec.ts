import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vite-plus/test'
import { createNavigation } from '../../site/navigation-model'
import { resolveSiteUrl } from '../../site/seo'
import { difyUiPaths } from '../api/dify-ui'
import { readContentSource } from '../content-source'
import {
  EXCLUDED_PACKAGE_SECTIONS,
  exportPackageDocs,
  renderPackageDocsReadme,
  renderPackageLlms,
  rewriteMarkdownLinks,
  verifyPackageDocs,
} from '../package-docs'

const docsRoot = path.resolve(import.meta.dirname, '../../..')
const difyUiRoot = difyUiPaths().root
const canonicalOrigin = resolveSiteUrl('')
const tempDirs: string[] = []

function makeTempDir() {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'dify-ui-package-docs-'))
  tempDirs.push(dir)
  return dir
}

function writeFiles(root: string, files: Record<string, string>) {
  for (const [relPath, content] of Object.entries(files)) {
    const fullPath = path.join(root, relPath)
    mkdirSync(path.dirname(fullPath), { recursive: true })
    writeFileSync(fullPath, content)
  }
}

function createSampleContent(root: string) {
  writeFiles(root, {
    'meta.json': JSON.stringify({
      title: 'Dify UI',
      description: 'Design system primitives.',
      pages: ['get-started', 'components', 'contributing'],
    }),
    'get-started/meta.json': JSON.stringify({
      title: 'Get started',
      pages: ['overview'],
    }),
    'get-started/overview/index.mdx':
      '---\ntitle: Overview\ndescription: Package overview.\n---\n\nOverview.\n',
    'components/meta.json': JSON.stringify({
      title: 'Components',
      pages: ['button'],
    }),
    'components/button/index.mdx':
      '---\ntitle: Button\ndescription: Action button.\n---\n\nButton.\n',
    'contributing/meta.json': JSON.stringify({
      title: 'Contributing',
      pages: ['testing'],
    }),
    'contributing/testing/index.mdx':
      '---\ntitle: Testing\ndescription: Maintainer guide.\n---\n\nInternal.\n',
  })
}

afterEach(() => {
  while (tempDirs.length > 0) {
    rmSync(tempDirs.pop()!, { recursive: true, force: true })
  }
})

describe('rewriteMarkdownLinks', () => {
  const included = new Set([
    'llms.txt',
    'README.md',
    'components/button.md',
    'components/icon-button.md',
    'components/foo(bar).md',
    'guides/accessible-names.md',
    'get-started/overview.md',
  ])

  it('rewrites internal links, reference definitions, angle-bracket URLs, and balanced parens while preserving labels and titles', () => {
    const input = [
      'Use [`IconButton`](/components/icon-button.md) and [/components/button.md](/components/button.md#anatomy).',
      'See [Accessible names](/guides/accessible-names.md#start-here (Naming)) and [angle](</llms.txt>).',
      'Balanced parens: [Foo](/components/foo(bar).md).',
      '',
      '[`Button`]: /components/button.md "Button docs"',
      '[testing]: </contributing/testing.md#unit>',
    ].join('\n')

    const output = rewriteMarkdownLinks(input, 'components/button.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        'Use [`IconButton`](./icon-button.md) and [/components/button.md](./button.md#anatomy).',
        'See [Accessible names](../guides/accessible-names.md#start-here (Naming)) and [angle](<../llms.txt>).',
        'Balanced parens: [Foo](./foo(bar).md).',
        '',
        '[`Button`]: ./button.md "Button docs"',
        `[testing]: <${canonicalOrigin}/contributing/testing.md#unit>`,
      ].join('\n'),
    )
  })

  it('rewrites excluded site links to canonical online URLs and leaves external, anchor, and protocol-relative links unchanged', () => {
    const input = [
      'Maintainers follow [Testing](/contributing/testing.md#unit) and [full](/llms-full.txt).',
      'Upstream: [Base UI](https://base-ui.com/react), [cdn](//cdn.example.com/a.js), and [local](#examples).',
    ].join('\n')

    const output = rewriteMarkdownLinks(input, 'get-started/overview.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        `Maintainers follow [Testing](${canonicalOrigin}/contributing/testing.md#unit) and [full](${canonicalOrigin}/llms-full.txt).`,
        'Upstream: [Base UI](https://base-ui.com/react), [cdn](//cdn.example.com/a.js), and [local](#examples).',
      ].join('\n'),
    )
  })

  it('handles CRLF, escaped backticks, blockquote fences, and indented code blocks accurately', () => {
    const input = [
      'Inline `[fake](/components/button.md)` and escaped \\`[real](/components/icon-button.md)\\`.',
      '',
      '```md',
      '[inside-fence](/components/button.md)',
      '```',
      '',
      '> ```md',
      '> [inside-callout-fence](/components/button.md)',
      '> ```',
      '',
      '    [indented-code](/components/button.md)',
      '',
      'After fence: [Overview](/get-started/overview.md).',
      '',
      '[`ref`]: /components/icon-button.md',
    ].join('\r\n')

    const output = rewriteMarkdownLinks(input, 'components/button.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        'Inline `[fake](/components/button.md)` and escaped \\`[real](./icon-button.md)\\`.',
        '',
        '```md',
        '[inside-fence](/components/button.md)',
        '```',
        '',
        '> ```md',
        '> [inside-callout-fence](/components/button.md)',
        '> ```',
        '',
        '    [indented-code](/components/button.md)',
        '',
        'After fence: [Overview](../get-started/overview.md).',
        '',
        '[`ref`]: ./icon-button.md',
      ].join('\r\n'),
    )
  })
})

describe('renderPackageLlms and renderPackageDocsReadme', () => {
  it('uses Fumadocs loader and llms() to exclude maintainer sections and emit relative ./ links', () => {
    const contentDir = makeTempDir()
    createSampleContent(contentDir)

    const consumerSource = readContentSource(contentDir, {
      excludeSections: EXCLUDED_PACKAGE_SECTIONS,
    })
    const { navigation } = createNavigation(consumerSource)
    const llmsText = renderPackageLlms(consumerSource)

    expect(llmsText).not.toContain('Contributing')
    expect(llmsText).not.toContain('/contributing/testing.md')
    expect(llmsText).toContain('  - [Overview](./get-started/overview.md): Package overview.')
    expect(llmsText).toContain('  - [Button](./components/button.md): Action button.')
    expect(llmsText.endsWith('\n')).toBe(true)

    const readme = renderPackageDocsReadme(navigation, {
      origin: canonicalOrigin,
      packageName: '@langgenius/dify-ui',
      version: '0.1.1',
    })
    expect(readme).toContain('# @langgenius/dify-ui docs')
    expect(readme).toContain('`0.1.1`')
    expect(readme).toContain(canonicalOrigin)
    expect(readme).toContain('[`llms.txt`](./llms.txt)')
    expect(readme).toContain('**Get started** (1 page)')
    expect(readme).toContain('**Components** (1 page)')
    expect(readme).not.toContain('Contributing')
  })
})

describe('exportPackageDocs and verifyPackageDocs', () => {
  it('exports consumer pages cleanly, removes stale files, excludes contributing, and passes verification', () => {
    const contentDir = makeTempDir()
    const distDir = makeTempDir()
    const outDir = path.join(makeTempDir(), 'docs')
    createSampleContent(contentDir)
    writeFiles(outDir, { 'stale/old.md': '# Stale\n' })

    writeFiles(distDir, {
      'get-started/overview.md': [
        '# Overview',
        '',
        'See [`Button`], [llms.txt](/llms.txt), [llms-full.txt](/llms-full.txt), and [Testing](/contributing/testing.md).',
        '',
        '[`Button`]: /components/button.md',
      ].join('\n'),
      'components/button.md': [
        '# Button',
        '',
        'Start from [Overview](/get-started/overview.md).',
        '',
        '```tsx',
        '<Button>Save</Button>',
        '```',
      ].join('\n'),
      'contributing/testing.md': '# Testing\n\nInternal only.\n',
    })

    const result = exportPackageDocs({
      contentDir,
      distDir,
      outDir,
      origin: canonicalOrigin,
      packageName: '@langgenius/dify-ui',
      version: '0.1.1',
    })
    expect(result.pages).toEqual(['get-started/overview.md', 'components/button.md'])
    expect(existsSync(path.join(outDir, 'contributing'))).toBe(false)
    expect(existsSync(path.join(outDir, 'stale/old.md'))).toBe(false)

    const overview = readFileSync(path.join(outDir, 'get-started/overview.md'), 'utf8')
    expect(overview).toContain('[`Button`]: ../components/button.md')
    expect(overview).toContain('[llms.txt](../llms.txt)')
    expect(overview).toContain(`[llms-full.txt](${canonicalOrigin}/llms-full.txt)`)
    expect(overview).toContain(`[Testing](${canonicalOrigin}/contributing/testing.md)`)

    expect(() => verifyPackageDocs({ outDir, expectedPages: result.pages })).not.toThrow()
  })

  it('fails clearly when prerendered dist output is missing', () => {
    const contentDir = makeTempDir()
    const distDir = makeTempDir()
    const outDir = path.join(makeTempDir(), 'docs')
    createSampleContent(contentDir)

    expect(() =>
      exportPackageDocs({
        contentDir,
        distDir,
        outDir,
        origin: canonicalOrigin,
        packageName: '@langgenius/dify-ui',
      }),
    ).toThrow(/Missing prerendered Markdown page/)
  })

  it('rejects broken inline/reference links, directory links, escaping paths, root links, excluded dirs, and unrendered JSX', () => {
    const parent = makeTempDir()
    const outDir = path.join(parent, 'docs')
    writeFiles(parent, { 'secret.md': '# Outside\n' })

    const baseFiles = {
      'llms.txt': '# Dify UI\n\n- Components\n  - [Button](./components/button.md): Button.\n',
      'README.md': '# Docs\n\nSee [llms](./llms.txt).\n',
    }

    writeFiles(outDir, {
      ...baseFiles,
      'components/button.md': '# Button\n\nBroken [missing](./does-not-exist.md).\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /broken relative link/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nSee [`ref`].\n\n[`ref`]: ./missing-ref.md\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /broken relative link/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nDirectory [dir](../components).\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /broken relative link/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nEscape [outside](../../secret.md).\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /escapes docs directory/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nSee [`Button`].\n\n[`Button`]: /components/button.md\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /unrewritten root-relative link/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\n<Demo name="hero" />\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /unrendered JSX/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nValid prose.\n',
      'contributing/testing.md': '# Internal\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /Excluded section "contributing"/,
    )
  })
})

describe('docs origin and packaging single source of truth', () => {
  it('keeps seo.ts, dify-ui package.json, README.md, and wrangler.jsonc aligned', () => {
    const difyUiPackage = JSON.parse(
      readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8'),
    ) as {
      homepage?: string
      files?: string[]
      scripts?: Record<string, string>
    }
    const wrangler = readFileSync(path.join(docsRoot, 'wrangler.jsonc'), 'utf8')
    const readme = readFileSync(path.join(difyUiRoot, 'README.md'), 'utf8')
    const expectedHost = new URL(canonicalOrigin).host

    expect(difyUiPackage.homepage).toBe(canonicalOrigin)
    expect(difyUiPackage.files).toContain('docs')
    expect(difyUiPackage.scripts?.['pack:docs']).toContain('export:package-docs')
    expect(difyUiPackage.scripts?.prepack).toContain('pack:docs')
    expect(difyUiPackage.scripts?.prepack).toContain('vp pack')
    expect(wrangler).toContain(`"pattern": "${expectedHost}"`)
    expect(readme).toContain(`[ui.langgenius.app]: ${canonicalOrigin}`)
    expect(readme).toContain(`${canonicalOrigin}/llms.txt`)
    expect(readme).toContain(`${canonicalOrigin}/llms-full.txt`)
    expect(readme).toContain(`${canonicalOrigin}/components/button.md`)
  })
})
