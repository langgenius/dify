import type { FoundationSources } from '../sources'
import { describe, expect, it } from 'vite-plus/test'
import { contrastRatio } from '../color'
import { readColorGroup, readColorGroups } from '../colors'
import { readShadows } from '../shadows'
import { readTypeScale } from '../typography'

const groupTokens = {
  'text-primary': ['#101828', '#fbfbfc'],
  'text-quaternary': ['rgb(16 24 40 / 0.3)', 'rgb(200 206 218 / 0.4)'],
  'background-default': ['#ffffff', '#222225'],
  'background-gradient-bg-fill-chat-bg-1': ['#f9fafb', '#222225'],
  'divider-regular': ['rgb(16 24 40 / 0.08)', 'rgb(200 206 218 / 0.14)'],
  'state-base-hover': ['rgb(200 206 218 / 0.2)', 'rgb(200 206 218 / 0.08)'],
  'state-accent-solid': ['#296dff', '#5289ff'],
  'effects-highlight': ['#ffffff', 'rgb(255 255 255 / 0.08)'],
  'shadow-shadow-1': ['rgb(9 9 11 / 0.03)', 'rgb(0 0 0 / 0.05)'],
  'components-button-primary-bg': ['#155aef', '#155aef'],
  'components-input-bg-normal': ['#c8ceda40', '#ffffff14'],
  'util-colors-orange-orange-50': ['#fef6ee', '#772917'],
  'util-colors-orange-orange-100': ['#fdead7', '#932f19'],
  'util-colors-blue-blue-50': ['#eff8ff', '#194185'],
  'workflow-canvas-workflow-bg': ['#f2f4f7', '#1d1d20'],
} satisfies Record<string, [string, string]>

function themeCss(theme: 'light' | 'dark', tokens: Record<string, [string, string]>) {
  const declarations = Object.entries(tokens).map(
    ([name, [light, dark]]) => `  --color-${name}: ${theme === 'light' ? light : dark};`,
  )
  return `html[data-theme='${theme}'] {\n${declarations.join('\n')}\n}`
}

function registryCss(names: string[]) {
  return `@theme inline {\n${names.map((name) => `  --color-${name}: var(--color-${name});`).join('\n')}\n}`
}

function sources(overrides: Partial<FoundationSources> = {}): FoundationSources {
  return {
    theme: registryCss(Object.keys(groupTokens)),
    light: themeCss('light', groupTokens),
    dark: themeCss('dark', groupTokens),
    styles: `@theme {
  --color-gray-25: #fcfcfd;
  --shadow-sm: 0px 1px 2px 0px rgba(16, 24, 40, 0.06);
  --shadow-xs: 0px 1px 2px 0px rgba(16, 24, 40, 0.05);
  --shadow-sm-no-bottom: 0px -1px 2px 0px rgba(16, 24, 40, 0.06);
  --shadow-primary-button: 0px 0px 0px 0.5px var(--color-shadow-shadow-10);
  --shadow-status-indicator-green-shadow: 0px 2px 6px 0px var(--color-components-badge-status-light-success-halo);
  --text-2xs: 0.625rem;
}`,
    utilities: `@utility system-xs-semibold { font-size: 12px; font-weight: 600; line-height: 16px; }
@utility system-kbd { font-size: 12px; font-weight: 500; line-height: 16px; }
@utility system-xs-regular { font-size: 12px; font-weight: 400; line-height: 16px; }
@utility system-2xs-medium-uppercase { font-size: 10px; font-weight: 500; text-transform: uppercase; line-height: 12px; }
@utility title-md-semibold { font-size: 0.875rem; font-weight: 600; line-height: 20px; }`,
    ...overrides,
  }
}

describe('readColorGroups', () => {
  it('fails when a registered token is missing from a theme', () => {
    const { 'text-primary': _removed, ...withoutPrimary } = groupTokens
    expect(() => readColorGroups(sources({ dark: themeCss('dark', withoutPrimary) }))).toThrow(
      '--color-text-primary is missing from themes/dark.css',
    )
  })

  it('fails when a token has no Foundations group', () => {
    const tokens = { ...groupTokens, 'mystery-token': ['#000000', '#ffffff'] } satisfies Record<
      string,
      [string, string]
    >
    expect(() =>
      readColorGroups(
        sources({
          theme: registryCss(Object.keys(tokens)),
          light: themeCss('light', tokens),
          dark: themeCss('dark', tokens),
        }),
      ),
    ).toThrow('--color-mystery-token')
  })

  it('rates text contrast against background-default in each theme', () => {
    const [table] = readColorGroup(sources(), 'text').sections
    expect(table?.kind === 'table' && table.tokens.map((token) => token.contrast)).toEqual([
      { light: { ratio: 17.74, decorative: false }, dark: { ratio: 15.34, decorative: false } },
      { light: { ratio: 1.95, decorative: true }, dark: { ratio: 2.79, decorative: true } },
    ])
  })

  it('splits sub-groups and lays utility colors out as a scale', () => {
    expect(
      readColorGroup(sources(), 'background').sections.map((section) => section.title),
    ).toEqual([null, 'Gradients'])
    expect(readColorGroup(sources(), 'state').sections.map((section) => section.title)).toEqual([
      'Base',
      'Accent',
    ])
    const [scale] = readColorGroup(sources(), 'utility').sections
    expect(scale?.kind === 'scale' && scale.steps).toEqual(['50', '100'])
    expect(scale?.kind === 'scale' && scale.families.map((family) => family.name)).toEqual([
      'orange',
      'blue',
    ])
  })
})

describe('contrastRatio', () => {
  it('composites translucent text before measuring', () => {
    expect(contrastRatio('#000000', '#ffffff')).toBe(21)
    expect(contrastRatio('rgb(0 0 0 / 0)', '#ffffff')).toBe(1)
  })
})

describe('readTypeScale', () => {
  it('groups utilities by their first segment and sorts by size then weight', () => {
    const scale = readTypeScale(sources())
    expect(scale.get('system')?.map((style) => style.name)).toEqual([
      'system-2xs-medium-uppercase',
      'system-xs-regular',
      'system-xs-semibold',
    ])
    expect(scale.get('kbd')?.map((style) => style.name)).toEqual(['system-kbd'])
    expect(scale.get('title')?.map((style) => style.name)).toEqual(['title-md-semibold'])
  })
})

describe('readShadows', () => {
  it('groups shadows and marks theme-dependent values', () => {
    const shadows = readShadows(sources())
    expect(shadows.get('elevation')?.map((shadow) => shadow.name)).toEqual([
      'shadow-xs',
      'shadow-sm',
    ])
    expect(shadows.get('edge')?.map((shadow) => shadow.name)).toEqual(['shadow-sm-no-bottom'])
    expect(shadows.get('component')?.map((shadow) => shadow.themed)).toEqual([true])
    expect(shadows.get('status')?.map((shadow) => shadow.themed)).toEqual([true])
  })

  it('fails on a shadow without a group', () => {
    const styles = '@theme {\n  --shadow-glow: 0 0 4px red;\n}'
    expect(() => readShadows(sources({ styles }))).toThrow('--shadow-glow')
  })
})
