import path from 'node:path'
import { describe, expect, it } from 'vite-plus/test'
import {
  checkDifyAttributeCoverage,
  loadModuleAttributes,
  parseModuleAttributes,
} from '../dify-attributes'

const componentsDir = path.resolve(import.meta.dirname, '../../../../content/components')

const avatarAttributes = {
  Avatar: {
    cssVariables: [
      { name: '--avatar-size', type: 'length', description: 'The avatar diameter.' },
      { name: '--avatar-font-size', type: 'length', description: 'The initials font size.' },
    ],
  },
}

describe('checkDifyAttributeCoverage', () => {
  it('accepts registered, inherited and private definitions', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        sources: [
          "'[--avatar-font-size:7px] [--avatar-size:--spacing(4)]' <span data-dify-avatar-ring='' data-open={open} />",
        ],
        parts: ['Avatar'],
        registered: avatarAttributes,
        inherited: new Set(['data-open']),
      }),
    ).toEqual([])
  })

  it('reports undocumented definitions and stale registry entries', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        sources: [
          "'[--avatar-size:--spacing(4)]' <span data-variant={variant} style={{ '--ring-width': 2 }} />",
        ],
        parts: ['Avatar'],
        registered: avatarAttributes,
        inherited: new Set(),
      }),
    ).toEqual([
      'avatar: --avatar-font-size is registered but Avatar no longer defines it',
      'avatar: data-variant is defined in source but not documented; add it to dataAttributes in attributes.ts beside the page, list it under internal with a reason, or rename it to data-dify-*',
      'avatar: --ring-width is defined in source but not documented; add it to cssVariables in attributes.ts beside the page, or to internal with a reason if consumers should not read or set it',
    ])
  })

  it('reports registered parts that are not documented', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        sources: ['--avatar-size --avatar-font-size'],
        parts: ['AvatarImage'],
        registered: avatarAttributes,
        inherited: new Set(),
      }),
    ).toEqual(['avatar: Avatar is registered but is not a documented part'])
  })
})

describe('loadModuleAttributes', () => {
  it('reads attributes.ts beside a component page', async () => {
    const { file, attributes } = await loadModuleAttributes(path.join(componentsDir, 'menu'))
    expect(file).toBe(path.join(componentsDir, 'menu/attributes.ts'))
    expect(attributes).toHaveProperty('MenuItem.dataAttributes')
  })

  it('returns no attributes for a page without attributes.ts', async () => {
    expect(await loadModuleAttributes(path.join(componentsDir, 'button'))).toEqual({
      file: null,
      attributes: {},
    })
  })
})

describe('parseModuleAttributes', () => {
  it('rejects a registry entry with an invalid attribute name', () => {
    expect(() =>
      parseModuleAttributes(
        { Avatar: { dataAttributes: [{ name: 'variant', type: null, description: 'x' }] } },
        'avatar/attributes.ts',
      ),
    ).toThrow(/avatar\/attributes\.ts must export `attributes`/)
  })
})

describe('checkDifyAttributeCoverage with internal definitions', () => {
  it('accepts internal definitions and reports stale ones', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'toast',
        sources: ["'[--toast-gap:8px]'", "'[--toast-peek:5px]'"],
        parts: ['Toaster'],
        registered: {
          Toaster: {
            internal: [
              { name: '--toast-gap', reason: 'Stacking geometry.' },
              { name: '--toast-scale', reason: 'Stacking geometry.' },
            ],
          },
        },
        inherited: new Set(),
      }),
    ).toEqual([
      'toast: --toast-scale is registered but Toaster no longer defines it',
      'toast: --toast-peek is defined in source but not documented; add it to cssVariables in attributes.ts beside the page, or to internal with a reason if consumers should not read or set it',
    ])
  })
})
