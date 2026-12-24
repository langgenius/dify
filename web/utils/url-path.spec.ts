import { describe, expect, it } from 'vitest'
import {
  canonicalizeRedirectPathname,
  getRouterPathname,
  searchParamsToRecord,
  splitSplat,
  stripBasePath,
  tryStripBasePath,
} from './url-path'

describe('url-path', () => {
  describe('canonicalizeRedirectPathname', () => {
    it('collapses repeated slashes and trims trailing slashes', () => {
      expect(canonicalizeRedirectPathname('//evil.com/apps/')).toBe('/evil.com/apps')
      expect(canonicalizeRedirectPathname('/apps//123///settings///')).toBe('/apps/123/settings')
    })

    it('preserves root and empty pathnames', () => {
      expect(canonicalizeRedirectPathname('/')).toBe('/')
      expect(canonicalizeRedirectPathname('///')).toBe('/')
      expect(canonicalizeRedirectPathname('')).toBe('')
    })
  })

  describe('tryStripBasePath', () => {
    it('returns the original pathname when basePath is empty', () => {
      expect(tryStripBasePath('/apps', '')).toBe('/apps')
    })

    it('returns root when pathname equals basePath', () => {
      expect(tryStripBasePath('/dify', '/dify')).toBe('/')
    })

    it('strips basePath when followed by a slash, query, or hash boundary', () => {
      expect(tryStripBasePath('/dify/apps', '/dify')).toBe('/apps')
      expect(tryStripBasePath('/dify?tab=1', '/dify')).toBe('?tab=1')
      expect(tryStripBasePath('/dify#section', '/dify')).toBe('#section')
    })

    it('returns null when basePath does not match on a path boundary or differs in case', () => {
      expect(tryStripBasePath('/dify-admin/apps', '/dify')).toBeNull()
      expect(tryStripBasePath('/other/apps', '/dify')).toBeNull()
      expect(tryStripBasePath('/DIFY/apps', '/dify')).toBeNull()
    })
  })

  describe('stripBasePath', () => {
    it('returns stripped path when basePath matches and original pathname otherwise', () => {
      expect(stripBasePath('/dify/apps', '/dify')).toBe('/apps')
      expect(stripBasePath('/dify-admin/apps', '/dify')).toBe('/dify-admin/apps')
    })
  })

  describe('getRouterPathname', () => {
    it('decodes segments while keeping encoded slashes escaped', () => {
      expect(getRouterPathname('/dify/hello%20world/a%2Fb', '/dify')).toBe('/hello world/a%2Fb')
    })

    it('falls back to the raw pathname when percent-encoding is malformed', () => {
      expect(getRouterPathname('/dify/%E0%A4%A', '/dify')).toBe('/%E0%A4%A')
      expect(getRouterPathname('/%E0%A4%A/apps', '/dify')).toBe('/%E0%A4%A/apps')
    })

    it('strips basePath case-insensitively including percent-encoded prefixes', () => {
      expect(getRouterPathname('/DIFY/apps', '/dify')).toBe('/apps')
      expect(getRouterPathname('/DIFY', '/dify')).toBe('/')
      expect(getRouterPathname('/%44ify/apps', '/dify')).toBe('/apps')
    })

    it('preserves original casing when a prefix only matches without a path boundary', () => {
      expect(getRouterPathname('/Dify-Admin/Apps', '/dify')).toBe('/Dify-Admin/Apps')
      expect(getRouterPathname('/DIFY_settings', '/dify')).toBe('/DIFY_settings')
    })

    it('returns the decoded pathname unchanged when basePath is empty', () => {
      expect(getRouterPathname('/Apps/My%20App', '')).toBe('/Apps/My App')
    })
  })

  describe('splitSplat', () => {
    it('splits non-empty path segments and ignores repeated or edge slashes', () => {
      expect(splitSplat('a/b/c')).toEqual(['a', 'b', 'c'])
      expect(splitSplat('/a//b/')).toEqual(['a', 'b'])
    })

    it('returns undefined for empty or slash-only inputs', () => {
      expect(splitSplat(undefined)).toBeUndefined()
      expect(splitSplat('')).toBeUndefined()
      expect(splitSplat('///')).toBeUndefined()
    })
  })

  describe('searchParamsToRecord', () => {
    it('maps single values to strings and repeated keys to string arrays', () => {
      const params = new URLSearchParams('page=1&tag=a&tag=b&empty=')
      expect(searchParamsToRecord(params)).toEqual({
        page: '1',
        tag: ['a', 'b'],
        empty: '',
      })
    })

    it('returns an empty object for empty search params', () => {
      expect(searchParamsToRecord(new URLSearchParams())).toEqual({})
    })
  })
})
