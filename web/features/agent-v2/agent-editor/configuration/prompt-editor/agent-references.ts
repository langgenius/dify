import {
  MAX_ROSTER_AGENT_REFERENCE_LABEL_LENGTH,
  normalizeRosterAgentReferenceId,
  parseRosterReferenceToken,
  ROSTER_AGENT_REFERENCE_REGEX,
} from '@/app/components/base/prompt-editor/plugins/roster-reference-block/utils'

const agentReferenceMatches = new RegExp(ROSTER_AGENT_REFERENCE_REGEX.source, 'gu')

export function formatPromptAgentReference(id: string, name: string) {
  const agentId = normalizeRosterAgentReferenceId(id)
  if (!agentId) throw new Error('Invalid Agent reference ID')

  const cleanedLabel = name.replace(/[§\n\r]+/g, ' ').trim()
  const label = Array.from(cleanedLabel).slice(0, MAX_ROSTER_AGENT_REFERENCE_LABEL_LENGTH).join('')
  return `[§agent:${agentId}:${label.trimEnd() || agentId}§]`
}

export function getPromptAgentReferenceIds(prompt: string): ReadonlySet<string> {
  const ids = new Set<string>()
  for (const [match] of prompt.matchAll(agentReferenceMatches)) {
    const reference = parseRosterReferenceToken(match)
    if (reference?.kind === 'agent') ids.add(reference.id)
  }
  return ids
}
