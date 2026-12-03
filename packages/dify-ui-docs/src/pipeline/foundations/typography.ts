import type { FoundationSources } from './sources'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'
import { readThemeBlock, readUtilities } from './css'
import { sourceFiles } from './sources'

const typeGroupIds = ['system', 'body', 'title', 'code', 'kbd'] as const

type TypeGroupId = (typeof typeGroupIds)[number]

type TypeStyle = {
  name: string
  fontSize: string
  fontWeight: string
  lineHeight: string
  textTransform: 'uppercase' | null
}

type ThemeKey = {
  name: string
  value: string
}

function typeGroupOf(name: string): TypeGroupId | null {
  if (name === 'system-kbd') return 'kbd'
  const [first = ''] = name.split('-')
  return typeGroupIds.find((group) => group === first) ?? null
}

function pixels(value: string) {
  const match = /^([\d.]+)(px|rem)$/.exec(value)
  if (!match) throw new Error(`Unsupported font size ${value}`)
  return Number(match[1]) * (match[2] === 'rem' ? 16 : 1)
}

function readTypeStyle(name: string, declarations: Record<string, string>): TypeStyle {
  const fontSize = declarations['font-size']
  const fontWeight = declarations['font-weight']
  const lineHeight = declarations['line-height']
  if (!fontSize || !fontWeight || !lineHeight)
    throw new Error(
      `${sourceFiles.utilities}: @utility ${name} needs font-size, font-weight and line-height`,
    )
  const textTransform = declarations['text-transform']
  if (textTransform !== undefined && textTransform !== 'uppercase')
    throw new Error(`${sourceFiles.utilities}: @utility ${name} has unsupported text-transform`)
  const known = new Set(['font-size', 'font-weight', 'line-height', 'text-transform'])
  const extra = Object.keys(declarations).filter((property) => !known.has(property))
  if (extra.length > 0)
    throw new Error(
      `${sourceFiles.utilities}: @utility ${name} has unsupported ${extra.join(', ')}`,
    )
  return {
    name,
    fontSize,
    fontWeight,
    lineHeight,
    textTransform: textTransform ?? null,
  }
}

function compareTypeStyles(a: TypeStyle, b: TypeStyle) {
  return pixels(a.fontSize) - pixels(b.fontSize) || Number(a.fontWeight) - Number(b.fontWeight)
}

function readTypeScale(sources: FoundationSources) {
  const groups = new Map<TypeGroupId, TypeStyle[]>()
  const unplaced: string[] = []
  for (const utility of readUtilities(sources.utilities)) {
    const group = typeGroupOf(utility.name)
    if (!group) {
      unplaced.push(utility.name)
      continue
    }
    groups.set(group, [
      ...(groups.get(group) ?? []),
      readTypeStyle(utility.name, utility.declarations),
    ])
  }
  if (unplaced.length > 0)
    throw new Error(`Type utilities without a Foundations group: ${unplaced.join(', ')}`)
  for (const styles of groups.values()) styles.sort(compareTypeStyles)
  return groups
}

function readTypeGroup(sources: FoundationSources, group: TypeGroupId) {
  const styles = readTypeScale(sources).get(group)
  if (!styles) throw new Error(`Type group ${group} has no utilities`)
  return styles
}

function readExtraThemeKeys(sources: FoundationSources): ThemeKey[] {
  return readThemeBlock(sources.styles, sourceFiles.styles, false).filter(
    ({ name }) => !name.startsWith('color-') && !name.startsWith('shadow-'),
  )
}

function code(text: string) {
  return `\`${text}\``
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

export {
  readExtraThemeKeys,
  readTypeGroup,
  readTypeScale,
  themeKeysMarkdown,
  typeGroupIds,
  typeScaleMarkdown,
}

export type { ThemeKey, TypeGroupId, TypeStyle }
