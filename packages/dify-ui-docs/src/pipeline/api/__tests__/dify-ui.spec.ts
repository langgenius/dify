import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vite-plus/test'
import { readModuleGraph, resolveDifyUiModule } from '../dify-ui'

const tempDirs: string[] = []

function makeTempDir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'dify-ui-graph-'))
  tempDirs.push(dir)
  return dir
}

function writeFiles(root: string, files: Record<string, string>) {
  for (const [relativePath, content] of Object.entries(files)) {
    const filePath = path.join(root, relativePath)
    fs.mkdirSync(path.dirname(filePath), { recursive: true })
    fs.writeFileSync(filePath, content, 'utf8')
  }
}

afterEach(() => {
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop()
    if (dir) fs.rmSync(dir, { recursive: true, force: true })
  }
})

describe('readModuleGraph', () => {
  it('keeps sibling public entrypoints out of the own-module graph by default', () => {
    const entry = resolveDifyUiModule('password-field')
    const ownFiles = readModuleGraph(entry).map((item) => item.file)

    expect(ownFiles).toContain(entry)
    expect(ownFiles).not.toContain(resolveDifyUiModule('input-group'))
    expect(ownFiles).not.toContain(resolveDifyUiModule('icon-button'))
  })

  it('includes transitive cross-subpath dependencies when includePublicEntries is enabled', () => {
    const entry = resolveDifyUiModule('password-field')
    const dependencyFiles = readModuleGraph(entry, { includePublicEntries: true }).map(
      (item) => item.file,
    )

    expect(dependencyFiles).toContain(entry)
    expect(dependencyFiles).toContain(resolveDifyUiModule('input-group'))
    expect(dependencyFiles).toContain(resolveDifyUiModule('icon-button'))
    expect(dependencyFiles).toContain(resolveDifyUiModule('cn'))
    expect(dependencyFiles).toEqual(
      [...dependencyFiles].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)),
    )
  })

  it('handles cycles across sibling public entrypoints and returns a deterministic sorted graph', () => {
    const dir = makeTempDir()
    writeFiles(dir, {
      'alpha/index.tsx': [
        "import { Beta } from '../beta'",
        "import { zHelper } from './z-helper'",
        'export const Alpha = () => [Beta, zHelper]',
      ].join('\n'),
      'alpha/z-helper.ts': "import { aHelper } from './a-helper'\nexport const zHelper = aHelper\n",
      'alpha/a-helper.ts': "import { Beta } from '../beta'\nexport const aHelper = Beta\n",
      'beta/index.tsx': [
        "import { Alpha } from '../alpha'",
        "import { shared } from '../shared/util'",
        'export const Beta = () => [Alpha, shared]',
      ].join('\n'),
      'shared/util.ts': "import { Beta } from '../beta'\nexport const shared = Beta\n",
    })

    const alphaEntry = path.join(dir, 'alpha/index.tsx')
    const betaEntry = path.join(dir, 'beta/index.tsx')
    const publicEntries = new Set([alphaEntry, betaEntry])

    const ownFiles = readModuleGraph(alphaEntry, { publicEntries }).map((item) =>
      path.relative(dir, item.file),
    )
    expect(ownFiles).toEqual(['alpha/a-helper.ts', 'alpha/index.tsx', 'alpha/z-helper.ts'])

    const fullFiles = readModuleGraph(alphaEntry, {
      includePublicEntries: true,
      publicEntries,
    }).map((item) => path.relative(dir, item.file))
    expect(fullFiles).toEqual([
      'alpha/a-helper.ts',
      'alpha/index.tsx',
      'alpha/z-helper.ts',
      'beta/index.tsx',
      'shared/util.ts',
    ])
  })
})
