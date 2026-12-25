import type { FileTreeIconType } from '@langgenius/dify-ui/file-tree'

type RosterReferenceKind =
  | 'agent'
  | 'skill'
  | 'file'
  | 'tool-all'
  | 'tool'
  | 'cli_tool'
  | 'knowledge'

export type RosterReferenceToken = {
  kind: RosterReferenceKind
  id: string
  label: string
}

// The UUID distinguishes Agent references from legacy output tokens such as [§agent:Report:output§].
const uuidHex = '[0-9a-fA-F]'
const uuidBody = `${uuidHex}{8}(?:-?${uuidHex}{4}){3}-?${uuidHex}{12}`
const agentIdPattern = String.raw`(?:${uuidBody}|\{${uuidBody}\})`
export const MAX_ROSTER_AGENT_REFERENCE_LABEL_LENGTH = 255
export const ROSTER_AGENT_REFERENCE_REGEX = new RegExp(
  String.raw`\[§agent:${agentIdPattern}(?::[^§\n\r]{0,${MAX_ROSTER_AGENT_REFERENCE_LABEL_LENGTH}})?§\]`,
  'u',
)
export const ROSTER_REFERENCE_REGEX = new RegExp(
  String.raw`\[§(?:skill|file|tool-all|tool|cli_tool|knowledge):[^\]§\n\r]+§\]|${ROSTER_AGENT_REFERENCE_REGEX.source}`,
  'u',
)

const KNOWN_KINDS = new Set<RosterReferenceKind>([
  'agent',
  'skill',
  'file',
  'tool-all',
  'tool',
  'cli_tool',
  'knowledge',
])

export function normalizeRosterAgentReferenceId(id: string) {
  const hex = id
    .replace(/^\{|\}$/g, '')
    .replaceAll('-', '')
    .toLowerCase()
  if (!/^[0-9a-f]{32}$/.test(hex)) return null

  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

export function parseRosterReferenceToken(text: string): RosterReferenceToken | null {
  if (!text.startsWith('[§') || !text.endsWith('§]')) return null

  const body = text.slice(2, -2)
  const firstColonIndex = body.indexOf(':')
  if (firstColonIndex === -1) return null

  const kind = body.slice(0, firstColonIndex) as RosterReferenceKind
  if (!KNOWN_KINDS.has(kind)) return null

  const rest = body.slice(firstColonIndex + 1)
  const secondColonIndex = rest.indexOf(':')
  const id = secondColonIndex === -1 ? rest : rest.slice(0, secondColonIndex)
  const label = secondColonIndex === -1 ? id : rest.slice(secondColonIndex + 1)

  if (kind === 'agent') {
    if (ROSTER_AGENT_REFERENCE_REGEX.exec(text)?.[0] !== text) return null

    const agentId = normalizeRosterAgentReferenceId(id)
    return agentId ? { kind, id: agentId, label: label || agentId } : null
  }

  if (!id || !label) return null

  return {
    kind,
    id,
    label,
  }
}

const codeFileExtensions = new Set([
  'css',
  'go',
  'html',
  'htm',
  'js',
  'jsx',
  'py',
  'rb',
  'rs',
  'scss',
  'sh',
  'ts',
  'tsx',
  'vue',
  'yaml',
  'yml',
])
const imageFileExtensions = new Set([
  'apng',
  'avif',
  'bmp',
  'gif',
  'ico',
  'jpeg',
  'jpg',
  'png',
  'svg',
  'webp',
])
const tableFileExtensions = new Set(['csv', 'xls', 'xlsx'])
const archiveFileExtensions = new Set(['7z', 'gz', 'rar', 'tar', 'zip'])

export function getRosterReferenceFileIconType(label: string): FileTreeIconType {
  const extension = label.includes('.') ? label.split('.').pop()?.toLowerCase() : undefined

  if (!extension) return 'folder'
  if (imageFileExtensions.has(extension)) return 'image'
  if (extension === 'pdf') return 'pdf'
  if (extension === 'md' || extension === 'markdown' || extension === 'mdx') return 'markdown'
  if (extension === 'json') return 'json'
  if (tableFileExtensions.has(extension)) return 'table'
  if (archiveFileExtensions.has(extension)) return 'archive'
  if (codeFileExtensions.has(extension)) return 'code'
  if (extension === 'txt') return 'text'

  return 'file'
}

export function getRosterReferenceIconClassName(token: RosterReferenceToken) {
  switch (token.kind) {
    case 'agent':
      return 'i-ri-robot-line text-text-accent'
    case 'skill':
      return 'i-custom-public-agent-building-blocks text-text-tertiary'
    case 'file':
      return ''
    case 'tool-all':
    case 'tool':
      return 'i-custom-public-other-default-tool-icon text-[#ef5b39]'
    case 'cli_tool':
      return 'i-ri-terminal-box-line text-text-primary-on-surface'
    case 'knowledge':
      return 'i-ri-book-open-line'
  }
}
