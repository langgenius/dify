import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vite-plus/test'
import { createNavigation } from '../../site/navigation-model'
import { resolveSiteUrl } from '../../site/seo'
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
const difyUiRoot = path.resolve(docsRoot, '../dify-ui')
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
    'guides/accessible-names.md',
    'get-started/overview.md',
  ])

  it('rewrites internal links to relative paths and preserves anchors and titles', () => {
    const input = [
      'Use [`IconButton`](/components/icon-button.md) for icon-only actions.',
      'See [Accessible names](/guides/accessible-names.md#start-here "Naming") and [index](/llms.txt).',
      'Self link: [Button](/components/button.md#anatomy).',
    ].join('\n')

    const output = rewriteMarkdownLinks(input, 'components/button.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        'Use [`IconButton`](./icon-button.md) for icon-only actions.',
        'See [Accessible names](../guides/accessible-names.md#start-here "Naming") and [index](../llms.txt).',
        'Self link: [Button](./button.md#anatomy).',
      ].join('\n'),
    )
  })

  it('rewrites excluded site links to canonical online URLs and leaves external links unchanged', () => {
    const input = [
      'Maintainers follow [Testing](/contributing/testing.md#unit) and [full](/llms-full.txt).',
      'Upstream: [Base UI](https://base-ui.com/react) and [local](#examples).',
    ].join('\n')

    const output = rewriteMarkdownLinks(input, 'get-started/overview.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        `Maintainers follow [Testing](${canonicalOrigin}/contributing/testing.md#unit) and [full](${canonicalOrigin}/llms-full.txt).`,
        'Upstream: [Base UI](https://base-ui.com/react) and [local](#examples).',
      ].join('\n'),
    )
  })

  it('does not rewrite links inside fenced code blocks or inline code spans', () => {
    const input = [
      'Inline code `[fake](/components/button.md)` stays literal, [real](/components/icon-button.md) rewrites.',
      '```md',
      '[inside-fence](/components/button.md)',
      '```',
      '~~~md',
      '[inside-tilde](/contributing/testing.md)',
      '~~~',
    ].join('\n')

    const output = rewriteMarkdownLinks(input, 'components/button.md', included, canonicalOrigin)
    expect(output).toBe(
      [
        'Inline code `[fake](/components/button.md)` stays literal, [real](./icon-button.md) rewrites.',
        '```md',
        '[inside-fence](/components/button.md)',
        '```',
        '~~~md',
        '[inside-tilde](/contributing/testing.md)',
        '~~~',
      ].join('\n'),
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
  it('exports consumer pages cleanly, excludes contributing, and passes verification', () => {
    const contentDir = makeTempDir()
    const distDir = makeTempDir()
    const outDir = path.join(makeTempDir(), 'docs')
    createSampleContent(contentDir)

    writeFiles(distDir, {
      'get-started/overview.md': [
        '# Overview',
        '',
        'See [Button](/components/button.md), [llms.txt](/llms.txt), [llms-full.txt](/llms-full.txt), and [Testing](/contributing/testing.md).',
      ].join('\n'),
      'components/button.md': [
        '# Button',
        '',
        'Start from [Overview](/get-started/overview.md).',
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

    const overview = readFileSync(path.join(outDir, 'get-started/overview.md'), 'utf8')
    expect(overview).toContain('[Button](../components/button.md)')
    expect(overview).toContain('[llms.txt](../llms.txt)')
    expect(overview).toContain(`[llms-full.txt](${canonicalOrigin}/llms-full.txt)`)
    expect(overview).toContain(`[Testing](${canonicalOrigin}/contributing/testing.md)`)

    expect(() => verifyPackageDocs({ outDir, expectedPages: result.pages })).not.toThrow()
  })

  it('rejects broken relative links and unrewritten root links during verification', () => {
    const outDir = makeTempDir()
    writeFiles(outDir, {
      'llms.txt': '# Dify UI\n\n- Components\n  - [Button](./components/button.md): Button.\n',
      'README.md': '# Docs\n\nSee [llms](./llms.txt).\n',
      'components/button.md': '# Button\n\nBroken [missing](./does-not-exist.md).\n',
    })

    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /broken relative link/,
    )

    writeFiles(outDir, {
      'components/button.md': '# Button\n\nLeftover [root](/components/button.md).\n',
    })
    expect(() => verifyPackageDocs({ outDir, expectedPages: ['components/button.md'] })).toThrow(
      /unrewritten root-relative link/,
    )
  })
})

describe('docs origin single source of truth', () => {
  it('keeps seo.ts, dify-ui package.json homepage, README.md, and wrangler.jsonc on the same domain', () => {
    const difyUiPackage = JSON.parse(
      readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8'),
    ) as { homepage?: string }
    const wrangler = readFileSync(path.join(docsRoot, 'wrangler.jsonc'), 'utf8')
    const readme = readFileSync(path.join(difyUiRoot, 'README.md'), 'utf8')
    const expectedHost = new URL(canonicalOrigin).host

    expect(difyUiPackage.homepage).toBe(canonicalOrigin)
    expect(wrangler).toContain(`"pattern": "${expectedHost}"`)
    expect(readme).toContain(`${canonicalOrigin}/llms.txt`)
  })
})
