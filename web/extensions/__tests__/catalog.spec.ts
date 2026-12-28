// @vitest-environment node
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { discoverExtensionPackages, resolveEnabledExtensionIds } from '../catalog'

const repoRoot = path.resolve(fileURLToPath(new URL('../../..', import.meta.url)))

describe('discoverExtensionPackages & resolveEnabledExtensionIds', () => {
  it('discovers workspace extensions from package.json difyExtension manifests', () => {
    const packages = discoverExtensionPackages(repoRoot, [])
    expect(Object.keys(packages)).toEqual(expect.arrayContaining(['education', 'file-scan']))
    expect(packages.education).toMatchObject({
      id: 'education',
      packageName: '@dify-ext/education',
      packageDir: 'packages/extensions/education',
    })
    expect(packages.education?.routesFile).toMatch(
      /packages\/extensions\/education\/src\/routes\.ts$/,
    )
    expect(packages['file-scan']?.policiesFile).toMatch(
      /packages\/extensions\/file-scan\/src\/policies\.ts$/,
    )
  })

  it('discovers out-of-repo extensions from extra roots', () => {
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dify-ext-discovery-'))
    try {
      const extDir = path.join(tmpRoot, 'acme-plugin')
      fs.mkdirSync(extDir, { recursive: true })
      fs.writeFileSync(
        path.join(extDir, 'package.json'),
        JSON.stringify({
          name: '@acme/dify-plugin',
          difyExtension: { id: 'acme-plugin', routesFile: 'src/routes.ts' },
        }),
      )
      const packages = discoverExtensionPackages(repoRoot, [tmpRoot])
      expect(packages['acme-plugin']).toMatchObject({
        id: 'acme-plugin',
        packageName: '@acme/dify-plugin',
        routesFile: path.join(extDir, 'src/routes.ts'),
      })
    } finally {
      fs.rmSync(tmpRoot, { recursive: true, force: true })
    }
  })

  it('enables all discovered extensions when unset or set to "all"', () => {
    const packages = discoverExtensionPackages(repoRoot, [])
    const allIds = Object.keys(packages)
    expect(resolveEnabledExtensionIds(undefined, packages)).toEqual(allIds)
    expect(resolveEnabledExtensionIds('all', packages)).toEqual(allIds)
    expect(resolveEnabledExtensionIds(' ALL ', packages)).toEqual(allIds)
  })

  it('enables no extensions when set to "none" or empty string', () => {
    const packages = discoverExtensionPackages(repoRoot, [])
    expect(resolveEnabledExtensionIds('', packages)).toEqual([])
    expect(resolveEnabledExtensionIds('   ', packages)).toEqual([])
    expect(resolveEnabledExtensionIds('none', packages)).toEqual([])
    expect(resolveEnabledExtensionIds('NONE', packages)).toEqual([])
  })

  it('resolves and deduplicates an explicit subset of extension ids', () => {
    const packages = discoverExtensionPackages(repoRoot, [])
    expect(resolveEnabledExtensionIds('file-scan', packages)).toEqual(['file-scan'])
    expect(resolveEnabledExtensionIds('education, file-scan, file-scan', packages)).toEqual([
      'education',
      'file-scan',
    ])
  })

  it('throws on unknown extension ids', () => {
    const packages = discoverExtensionPackages(repoRoot, [])
    expect(() => resolveEnabledExtensionIds('unknown-ext', packages)).toThrow(
      /Invalid DIFY_EXTENSIONS value\(s\): unknown-ext/,
    )
  })
})
