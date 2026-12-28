import { describe, expect, it } from 'vitest'
import { DIFY_EXTENSION_IDS, resolveEnabledExtensionIds } from '../catalog'

describe('resolveEnabledExtensionIds', () => {
  it('enables all registered extensions when unset or set to "all"', () => {
    expect(resolveEnabledExtensionIds(undefined)).toEqual(DIFY_EXTENSION_IDS)
    expect(resolveEnabledExtensionIds('all')).toEqual(DIFY_EXTENSION_IDS)
    expect(resolveEnabledExtensionIds(' ALL ')).toEqual(DIFY_EXTENSION_IDS)
  })

  it('enables no extensions when set to "none" or empty string', () => {
    expect(resolveEnabledExtensionIds('')).toEqual([])
    expect(resolveEnabledExtensionIds('   ')).toEqual([])
    expect(resolveEnabledExtensionIds('none')).toEqual([])
    expect(resolveEnabledExtensionIds('NONE')).toEqual([])
  })

  it('resolves and deduplicates an explicit subset of extension ids', () => {
    expect(resolveEnabledExtensionIds('file-scan')).toEqual(['file-scan'])
    expect(resolveEnabledExtensionIds('education, file-scan, file-scan')).toEqual([
      'education',
      'file-scan',
    ])
  })

  it('throws on unknown extension ids', () => {
    expect(() => resolveEnabledExtensionIds('unknown-ext')).toThrow(
      /Invalid DIFY_EXTENSIONS value\(s\): unknown-ext/,
    )
  })
})
