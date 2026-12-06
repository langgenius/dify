import path from 'node:path'
import { describe, expect, it } from 'vite-plus/test'
import { checkNavigation, compareMetaEntries } from '../navigation-check'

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
    expect(checkNavigation(path.resolve(import.meta.dirname, '../../../content'))).toEqual([])
  })
})
