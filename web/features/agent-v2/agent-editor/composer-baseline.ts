import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import { omit } from 'es-toolkit/object'
import isEqual from 'fast-deep-equal'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'

export const SERVER_OWNED_DRAFT_FIELDS = [
  'config_files',
  'call_agents',
  'allow_temporary_agents',
] as const
const COMPOSER_BASELINE_FIELDS_TO_IGNORE = [...SERVER_OWNED_DRAFT_FIELDS, 'config_skills'] as const

export function canAdvanceComposerBaseline(
  previous: AgentSoulConfig,
  latest: AgentSoulConfig,
  intended: AgentSoulConfig,
) {
  if (
    !isEqual(
      omit(previous, COMPOSER_BASELINE_FIELDS_TO_IGNORE),
      omit(latest, COMPOSER_BASELINE_FIELDS_TO_IGNORE),
    )
  )
    return false

  // Skill upload and removal can write the server draft before the form commits those edits.
  return (
    isEqual(previous.config_skills, latest.config_skills) ||
    isEqual(agentSoulConfigToFormState(latest).skills, agentSoulConfigToFormState(intended).skills)
  )
}
