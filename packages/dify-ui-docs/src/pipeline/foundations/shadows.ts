import type { FoundationSources } from './sources'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'
import { readThemeBlock } from './css'
import { sourceFiles } from './sources'

const shadowGroupIds = ['elevation', 'edge', 'component', 'status'] as const

type ShadowGroupId = (typeof shadowGroupIds)[number]

type ShadowToken = {
  name: string
  value: string
  themed: boolean
}

const elevationSteps = ['xs', 'sm', 'md', 'lg', 'xl', '2xl', '3xl']

function shadowGroupOf(name: string): ShadowGroupId | null {
  if (elevationSteps.includes(name)) return 'elevation'
  if (name.endsWith('-no-bottom')) return 'edge'
  if (name.startsWith('status-indicator-')) return 'status'
  if (name === 'primary-button') return 'component'
  return null
}

function readShadows(sources: FoundationSources) {
  const groups = new Map<ShadowGroupId, ShadowToken[]>()
  const unplaced: string[] = []
  for (const { name, value } of readThemeBlock(sources.styles, sourceFiles.styles, false)) {
    if (!name.startsWith('shadow-')) continue
    const token = name.slice('shadow-'.length)
    const group = shadowGroupOf(token)
    if (!group) {
      unplaced.push(`--${name}`)
      continue
    }
    groups.set(group, [
      ...(groups.get(group) ?? []),
      { name, value, themed: value.includes('var(--color-') },
    ])
  }
  if (unplaced.length > 0)
    throw new Error(`Shadows without a Foundations group: ${unplaced.join(', ')}`)
  for (const group of groups.values())
    group.sort(
      (a, b) =>
        elevationSteps.indexOf(a.name.slice('shadow-'.length)) -
        elevationSteps.indexOf(b.name.slice('shadow-'.length)),
    )
  return groups
}

function readShadowGroup(sources: FoundationSources, group: ShadowGroupId) {
  const shadows = readShadows(sources).get(group)
  if (!shadows) throw new Error(`Shadow group ${group} has no shadows`)
  return shadows
}

function shadowsMarkdown(shadows: ShadowToken[]) {
  return markdownTable([
    ['Utility', 'Value', 'Theme colors'],
    ...shadows.map((shadow) => [
      `\`${shadow.name}\``,
      `\`${shadow.value}\``,
      shadow.themed ? 'Yes' : 'No',
    ]),
  ])
}

export { readShadowGroup, readShadows, shadowGroupIds, shadowsMarkdown }

export type { ShadowGroupId, ShadowToken }
