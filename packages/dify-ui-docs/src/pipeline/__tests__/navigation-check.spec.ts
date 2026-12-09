import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vite-plus/test'
import {
  checkExportDocs,
  checkNavigation,
  compareExportDocs,
  compareMetaEntries,
} from '../navigation-check'

const contentDir = path.resolve(import.meta.dirname, '../../../content')
const tempDirs: string[] = []

function makeTempContent(files: string[]) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'dify-ui-nav-check-'))
  tempDirs.push(dir)
  for (const relPath of files) {
    const fullPath = path.join(dir, relPath)
    mkdirSync(path.dirname(fullPath), { recursive: true })
    writeFileSync(fullPath, '---\ntitle: Test\ndescription: Test.\n---\n')
  }
  return dir
}

afterEach(() => {
  while (tempDirs.length > 0) {
    rmSync(tempDirs.pop()!, { recursive: true, force: true })
  }
})

describe('navigation metadata', () => {
  it('accepts matching entries regardless of filesystem order', () => {
    expect(compareMetaEntries('meta.json', ['button', 'alert'], ['alert', 'button'])).toEqual([])
  })

  it('reports missing, orphaned and duplicate entries', () => {
    expect(
      compareMetaEntries('meta.json', ['button', 'button', 'dialog'], ['button', 'select']),
    ).toEqual([
      'meta.json lists button more than once',
      'meta.json lists missing dialog',
      'meta.json does not list select',
    ])
  })

  it('covers all documentation pages', () => {
    expect(checkNavigation(contentDir)).toEqual([])
  })
})

describe('public exports and docs parity', () => {
  it('accepts matching exports and docs regardless of order', () => {
    expect(compareExportDocs(['badge', 'cn', 'button'], ['button', 'badge', 'cn'])).toEqual([])
  })

  it('reports missing doc pages, stale doc pages, and duplicate slugs', () => {
    expect(
      compareExportDocs(['badge', 'button', 'dialog'], ['badge', 'badge', 'legacy-chip']),
    ).toEqual([
      'Duplicate documentation page "badge" across components and utilities',
      'Public export "button" is missing a documentation page under content/components/button/index.mdx or content/utilities/button/index.mdx',
      'Public export "dialog" is missing a documentation page under content/components/dialog/index.mdx or content/utilities/dialog/index.mdx',
      'Documentation page "legacy-chip" does not match any public subpath export in packages/dify-ui/package.json',
    ])
  })

  it('detects missing and stale pages on disk under components/ and utilities/', () => {
    const dir = makeTempContent([
      'components/button/index.mdx',
      'components/removed/index.mdx',
      'utilities/cn/index.mdx',
      'guides/overlays/index.mdx',
    ])
    expect(checkExportDocs(dir, ['button', 'cn'])).toEqual([
      'Documentation page "removed" does not match any public subpath export in packages/dify-ui/package.json',
    ])
    expect(checkExportDocs(dir, ['button', 'cn', 'removed', 'badge'])).toEqual([
      'Public export "badge" is missing a documentation page under content/components/badge/index.mdx or content/utilities/badge/index.mdx',
    ])
  })

  it('matches every public @langgenius/dify-ui subpath export to a doc page bidirectionally', () => {
    expect(checkExportDocs(contentDir)).toEqual([])
  })
})
