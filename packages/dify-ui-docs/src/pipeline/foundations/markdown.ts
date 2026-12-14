import type {
  ColorGroupView,
  ColorScaleSection,
  ColorSection,
  ColorTokenRow,
  ContrastValue,
  PaletteToken,
} from './colors'
import type { ShadowToken } from './shadows'
import type { ThemeKey, TypeStyle } from './typography'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'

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

function typeScaleMarkdown(styles: TypeStyle[]) {
  return markdownTable([
    ['Utility', 'Size', 'Weight', 'Line height', 'Transform'],
    ...styles.map((style) => [
      code(style.name),
      style.fontSize,
      style.fontWeight,
      style.lineHeight,
      style.textTransform ?? '—',
    ]),
  ])
}

function themeKeysMarkdown(keys: ThemeKey[]) {
  return markdownTable([
    ['Theme key', 'Value'],
    ...keys.map((key) => [code(`--${key.name}`), code(key.value)]),
  ])
}

function shadowsMarkdown(shadows: ShadowToken[]) {
  return markdownTable([
    ['Utility', 'Value', 'Theme colors'],
    ...shadows.map((shadow) => [
      code(shadow.name),
      code(shadow.value),
      shadow.themed ? 'Yes' : 'No',
    ]),
  ])
}

export {
  colorGroupMarkdown,
  paletteMarkdown,
  shadowsMarkdown,
  themeKeysMarkdown,
  typeScaleMarkdown,
}
