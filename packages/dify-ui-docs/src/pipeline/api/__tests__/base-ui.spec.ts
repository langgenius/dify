import { describe, expect, it } from 'vite-plus/test'
import {
  baseUiPartLabel,
  baseUiPartUrl,
  parseConstants,
  readBaseUiCssVariables,
  readBaseUiDataAttributes,
  resolveBaseUiPart,
} from '../base-ui'

describe('parseConstants', () => {
  it('reads the value, type and description of each documented constant', () => {
    const source = [
      '/**',
      ' * Present when the dialog is open.',
      ' */',
      'export declare const open = "data-open";',
      '/**',
      ' * Indicates how many dialogs are nested within.',
      ' * @type {number}',
      ' */',
      'export declare const nestedDialogs = "--nested-dialogs";',
    ].join('\n')
    expect(parseConstants(source)).toEqual([
      { value: 'data-open', type: null, description: 'Present when the dialog is open.' },
      {
        value: '--nested-dialogs',
        type: 'number',
        description: 'Indicates how many dialogs are nested within.',
      },
    ])
  })
})

describe('resolveBaseUiPart', () => {
  it('resolves a lowercased declaration path to the part on disk', () => {
    const part = resolveBaseUiPart(
      '/repo/node_modules/@base-ui/react/select/item-indicator/selectitemindicator.d.mts',
    )
    expect(part && baseUiPartLabel(part)).toBe('Select.ItemIndicator')
    expect(part && baseUiPartUrl(part)).toBe(
      'https://base-ui.com/react/components/select#itemindicator',
    )
  })

  it('names a single-part component without a part suffix', () => {
    const part = resolveBaseUiPart('/repo/node_modules/@base-ui/react/button/button.d.mts')
    expect(part && baseUiPartLabel(part)).toBe('Button')
    expect(part && baseUiPartUrl(part)).toBe('https://base-ui.com/react/components/button')
  })

  it('preserves acronym casing for single-part utilities', () => {
    const part = resolveBaseUiPart(
      '/repo/node_modules/@base-ui/react/csp-provider/cspprovider.d.mts',
    )
    expect(part && baseUiPartLabel(part)).toBe('CSPProvider')
    expect(part && baseUiPartUrl(part)).toBe('https://base-ui.com/react/utils/csp-provider')
  })

  it('ignores shared internals', () => {
    expect(resolveBaseUiPart('/repo/node_modules/@base-ui/react/internals/types.d.mts')).toBeNull()
  })

  it('reads the data attributes and CSS variables of a part', () => {
    const part = resolveBaseUiPart(
      '/repo/node_modules/@base-ui/react/select/positioner/selectpositioner.d.mts',
    )
    expect(part).not.toBeNull()
    if (!part) return
    expect(readBaseUiDataAttributes(part).map((attribute) => attribute.value)).toContain(
      'data-side',
    )
    expect(readBaseUiCssVariables(part).map((variable) => variable.value)).toContain(
      '--anchor-width',
    )
  })
})
