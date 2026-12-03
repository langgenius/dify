import { describe, expect, it } from 'vite-plus/test'
import { checkDifyAttributeCoverage } from '../dify-attributes'

describe('checkDifyAttributeCoverage', () => {
  it('accepts registered, inherited and private definitions', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        source:
          "'[--avatar-font-size:7px] [--avatar-size:--spacing(4)]' <span data-dify-avatar-ring='' data-open={open} />",
        parts: ['Avatar'],
        inherited: new Set(['data-open']),
      }),
    ).toEqual([])
  })

  it('reports undocumented definitions and stale registry entries', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        source:
          "'[--avatar-size:--spacing(4)]' <span data-variant={variant} style={{ '--ring-width': 2 }} />",
        parts: ['Avatar'],
        inherited: new Set(),
      }),
    ).toEqual([
      'avatar: --avatar-font-size is registered but Avatar no longer defines it',
      'avatar: data-variant is defined in source but not documented; register it in src/pipeline/api/dify-attributes.ts or rename it to data-dify-*',
      'avatar: --ring-width is defined in source but not documented; register it in src/pipeline/api/dify-attributes.ts or rename it to data-dify-*',
    ])
  })

  it('reports registered parts that are not documented', () => {
    expect(
      checkDifyAttributeCoverage({
        module: 'avatar',
        source: '--avatar-size --avatar-font-size',
        parts: ['AvatarImage'],
        inherited: new Set(),
      }),
    ).toEqual(['avatar: Avatar is registered but is not a documented part'])
  })
})
