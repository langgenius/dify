import type { CustomProperty } from './css'
import type { FoundationSources } from './sources'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'
import { contrastRatio, isTranslucent } from './color'
import { readThemeBlock, readThemeSelector } from './css'
import { sourceFiles } from './sources'

const colorGroupIds = [
  'text',
  'background',
  'border',
  'state',
  'effects',
  'shadow',
  'components',
  'utility',
  'product',
] as const

type ColorGroupId = (typeof colorGroupIds)[number]

type ThemeValue = {
  value: string
  translucent: boolean
}

type ContrastValue = {
  ratio: number
  decorative: boolean
}

type ColorTokenRow = {
  name: string
  light: ThemeValue
  dark: ThemeValue
  contrast: { light: ContrastValue; dark: ContrastValue } | null
}

type ColorTableSection = {
  kind: 'table'
  title: string | null
  tokens: ColorTokenRow[]
}

type ColorScaleFamily = {
  name: string
  prefix: string
  cells: (ColorTokenRow | null)[]
}

type ColorScaleSection = {
  kind: 'scale'
  title: string | null
  steps: string[]
  families: ColorScaleFamily[]
}

type ColorSection = ColorTableSection | ColorScaleSection

type ColorSurfaces = {
  light: string
  dark: string
}

type ColorGroupView = {
  group: ColorGroupId
  description: string | null
  usage: string[]
  surfaces: ColorSurfaces
  sections: ColorSection[]
}

type PaletteToken = {
  name: string
  value: ThemeValue
}

const productPrefixes = [
  { prefix: 'components-premium-', title: 'Premium components' },
  { prefix: 'workflow-', title: 'Workflow' },
  { prefix: 'saas-', title: 'SaaS' },
  { prefix: 'third-party-', title: 'Third party' },
  { prefix: 'dify-logo-', title: 'Dify logo' },
  { prefix: 'brand-', title: 'Brand' },
]

const groupPrefixes: Record<Exclude<ColorGroupId, 'product'>, string> = {
  text: 'text-',
  background: 'background-',
  border: 'divider-',
  state: 'state-',
  effects: 'effects-',
  shadow: 'shadow-',
  components: 'components-',
  utility: 'util-colors-',
}

const groupUsage: Record<ColorGroupId, string[]> = {
  text: ['text'],
  background: ['bg'],
  border: ['border'],
  state: ['bg', 'text', 'border'],
  effects: ['bg', 'border'],
  shadow: ['shadow'],
  components: ['bg', 'text', 'border'],
  utility: ['bg', 'text', 'border'],
  product: ['bg', 'text', 'border'],
}

type Placement = {
  group: ColorGroupId
  section: string | null
}

function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1)
}

function secondSegment(name: string, prefix: string) {
  return name.slice(prefix.length).split('-')[0] ?? ''
}

function sectionOf(group: ColorGroupId, name: string, prefix: string) {
  if (group === 'background') return name.startsWith('background-gradient-') ? 'Gradients' : null
  if (group === 'state' || group === 'components') return capitalize(secondSegment(name, prefix))
  return null
}

function placeToken(name: string): Placement | null {
  const product = productPrefixes.find(({ prefix }) => name.startsWith(prefix))
  if (product) return { group: 'product', section: product.title }
  for (const group of colorGroupIds) {
    if (group === 'product') continue
    const prefix = groupPrefixes[group]
    if (name.startsWith(prefix)) return { group, section: sectionOf(group, name, prefix) }
  }
  return null
}

function colorEntries(properties: CustomProperty[]) {
  return new Map(
    properties
      .filter(({ name }) => name.startsWith('color-'))
      .map(({ name, value }) => [name.slice('color-'.length), value]),
  )
}

function themeValue(value: string): ThemeValue {
  return { value, translucent: isTranslucent(value) }
}

function readThemePairs(sources: FoundationSources) {
  const registered = Array.from(
    colorEntries(readThemeBlock(sources.theme, sourceFiles.theme, true)).keys(),
  )
  const light = colorEntries(readThemeSelector(sources.light, 'light', sourceFiles.light))
  const dark = colorEntries(readThemeSelector(sources.dark, 'dark', sourceFiles.dark))
  const problems: string[] = []
  const known = new Set(registered)
  for (const [themeFile, values] of [
    [sourceFiles.light, light],
    [sourceFiles.dark, dark],
  ] as const) {
    for (const name of registered)
      if (!values.has(name)) problems.push(`--color-${name} is missing from ${themeFile}`)
    for (const name of values.keys())
      if (!known.has(name))
        problems.push(`--color-${name} in ${themeFile} is not registered in ${sourceFiles.theme}`)
  }
  if (problems.length > 0) throw new Error(`Unpaired color tokens:\n${problems.join('\n')}`)
  return registered.map((name) => ({
    name,
    light: light.get(name) ?? '',
    dark: dark.get(name) ?? '',
  }))
}

function readSurfaces(pairs: { name: string; light: string; dark: string }[]): ColorSurfaces {
  const surface = pairs.find(({ name }) => name === 'background-default')
  if (!surface) throw new Error('--color-background-default is not defined')
  return { light: surface.light, dark: surface.dark }
}

function contrastValue(foreground: string, background: string): ContrastValue {
  const ratio = contrastRatio(foreground, background)
  return { ratio, decorative: ratio < 4.5 }
}

function familyName(family: string) {
  const half = family.slice(0, (family.length - 1) / 2)
  return family === `${half}-${half}` ? half : family
}

function scaleSections(rows: ColorTokenRow[]): ColorSection[] {
  const families = new Map<string, Map<string, ColorTokenRow>>()
  const steps = new Set<string>()
  const others: ColorTokenRow[] = []
  for (const row of rows) {
    const match = /^util-colors-(.+)-(\d+)$/.exec(row.name)
    const family = match?.[1]
    const step = match?.[2]
    if (!family || !step) {
      others.push(row)
      continue
    }
    steps.add(step)
    const cells = families.get(family) ?? new Map<string, ColorTokenRow>()
    cells.set(step, row)
    families.set(family, cells)
  }
  const orderedSteps = Array.from(steps).sort((a, b) => Number(a) - Number(b))
  const sections: ColorSection[] = [
    {
      kind: 'scale',
      title: null,
      steps: orderedSteps,
      families: Array.from(families, ([name, cells]) => ({
        name: familyName(name),
        prefix: `util-colors-${name}-`,
        cells: orderedSteps.map((step) => cells.get(step) ?? null),
      })),
    },
  ]
  if (others.length > 0) sections.push({ kind: 'table', title: 'Other', tokens: others })
  return sections
}

function readColorGroups(sources: FoundationSources) {
  const pairs = readThemePairs(sources)
  const surfaces = readSurfaces(pairs)
  const unplaced: string[] = []
  const grouped = new Map<ColorGroupId, Map<string | null, ColorTokenRow[]>>()
  for (const pair of pairs) {
    const placement = placeToken(pair.name)
    if (!placement) {
      unplaced.push(`--color-${pair.name}`)
      continue
    }
    const row: ColorTokenRow = {
      name: pair.name,
      light: themeValue(pair.light),
      dark: themeValue(pair.dark),
      contrast:
        placement.group === 'text'
          ? {
              light: contrastValue(pair.light, surfaces.light),
              dark: contrastValue(pair.dark, surfaces.dark),
            }
          : null,
    }
    const sections = grouped.get(placement.group) ?? new Map<string | null, ColorTokenRow[]>()
    sections.set(placement.section, [...(sections.get(placement.section) ?? []), row])
    grouped.set(placement.group, sections)
  }
  if (unplaced.length > 0)
    throw new Error(`Color tokens without a Foundations group:\n${unplaced.join('\n')}`)
  return new Map(
    colorGroupIds.map((group): [ColorGroupId, ColorGroupView] => {
      const sections = grouped.get(group)
      if (!sections) throw new Error(`Color group ${group} has no tokens`)
      const rows = Array.from(sections.values()).flat()
      return [
        group,
        {
          group,
          description:
            group === 'product' ? 'Used by Dify product surfaces. Avoid in new primitives.' : null,
          usage: groupUsage[group].map((utility) => `${utility}-{token}`),
          surfaces,
          sections:
            group === 'utility'
              ? scaleSections(rows)
              : Array.from(sections, ([title, tokens]) => ({ kind: 'table', title, tokens })),
        },
      ]
    }),
  )
}

function readColorGroup(sources: FoundationSources, group: ColorGroupId) {
  const view = readColorGroups(sources).get(group)
  if (!view) throw new Error(`Unknown color group ${group}`)
  return view
}

function readPalette(sources: FoundationSources): PaletteToken[] {
  const tokens = Array.from(
    colorEntries(readThemeBlock(sources.styles, sourceFiles.styles, false)),
    ([name, value]) => ({ name, value: themeValue(value) }),
  )
  if (tokens.length === 0) throw new Error(`${sourceFiles.styles} has no palette overrides`)
  return tokens
}

function tokenCountLabel(count: number) {
  return `${count} ${count === 1 ? 'token' : 'tokens'}`
}

function code(text: string) {
  return `\`${text}\``
}

function contrastText(contrast: ContrastValue) {
  return `${contrast.ratio}:1${contrast.decorative ? ' (Decorative only)' : ''}`
}

function tokenTable(tokens: ColorTokenRow[]) {
  const withContrast = tokens.some((token) => token.contrast)
  return markdownTable([
    ['Token', 'Light', 'Dark', ...(withContrast ? ['Contrast'] : [])],
    ...tokens.map((token) => [
      code(token.name),
      code(token.light.value),
      code(token.dark.value),
      ...(token.contrast
        ? [`Light ${contrastText(token.contrast.light)}, dark ${contrastText(token.contrast.dark)}`]
        : []),
    ]),
  ])
}

function scaleTable(section: ColorScaleSection) {
  return markdownTable([
    ['Family', ...section.steps],
    ...section.families.map((family) => [
      `${family.name} (${code(`${family.prefix}*`)})`,
      ...family.cells.map((cell) =>
        cell ? `${code(cell.light.value)} / ${code(cell.dark.value)}` : '—',
      ),
    ]),
  ])
}

function sectionMarkdown(section: ColorSection, level: string) {
  const blocks: string[] = []
  if (section.title) {
    const count = section.kind === 'table' ? ` (${tokenCountLabel(section.tokens.length)})` : ''
    blocks.push(`${level} ${section.title}${count}`)
  }
  if (section.kind === 'scale')
    blocks.push(
      'Rows are color families and columns are steps. Each cell lists the light and dark value.',
      scaleTable(section),
    )
  else blocks.push(tokenTable(section.tokens))
  return blocks.join('\n\n')
}

function colorGroupMarkdown(view: ColorGroupView) {
  const usage = `Use as ${view.usage.map(code).join(', ')}.`
  return [
    ...(view.description ? [view.description] : []),
    usage,
    ...view.sections.map((section) => sectionMarkdown(section, '###')),
  ].join('\n\n')
}

function paletteMarkdown(tokens: PaletteToken[]) {
  return [
    `Use as ${['bg-{token}', 'text-{token}', 'border-{token}'].map(code).join(', ')}. Palette values do not change with the theme.`,
    markdownTable([
      ['Token', 'Value'],
      ...tokens.map((token) => [code(token.name), code(token.value.value)]),
    ]),
  ].join('\n\n')
}

export {
  colorGroupIds,
  colorGroupMarkdown,
  paletteMarkdown,
  readColorGroup,
  readColorGroups,
  readPalette,
}

export type {
  ColorGroupId,
  ColorGroupView,
  ColorScaleSection,
  ColorSection,
  ColorSurfaces,
  ColorTokenRow,
  ContrastValue,
  PaletteToken,
  ThemeValue,
}
