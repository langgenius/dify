import type { AgentCallCandidateRef } from '@dify/contracts/api/console/agent/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { zBadRequestError } from '@dify/contracts/api/console/agent/zod.gen'
import { ORPCError } from '@orpc/client'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getPromptAgentReferences } from '../prompt-editor/agent-references'

type PublishIssue = {
  name?: string
  reason: 'not_configured' | 'disabled'
}

export async function checkPromptAgentReferences({
  agentId,
  prompt,
  candidates,
  canReadReferences,
  queryClient,
}: {
  agentId: string
  prompt: string
  candidates: readonly AgentCallCandidateRef[]
  canReadReferences: boolean
  queryClient: QueryClient
}) {
  const labels = getPromptAgentReferences(prompt)
  const issues: PublishIssue[] = []
  if (!labels.size) return issues

  const kinds = new Map(candidates.map(({ agent_id, kind }) => [agent_id.toLowerCase(), kind]))
  const externalIds = new Set<string>()
  for (const [id, name] of labels) {
    const kind = kinds.get(id)
    if (!kind) issues.push({ name, reason: 'not_configured' })
    else if (kind === 'external') externalIds.add(id)
  }

  if (canReadReferences && externalIds.size) {
    // An external Agent may have changed since the editor opened. If the lookup
    // fails, let publication perform its own check instead of trusting stale data.
    const references = await queryClient
      .query(
        consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryOptions({
          input: { params: { agent_id: agentId } },
          staleTime: 0,
          retry: false,
          meta: { errorToast: false },
        }),
      )
      .catch(() => undefined)
    for (const { target, state, name } of references?.items ?? []) {
      const id = target.id.toLowerCase()
      if (target.kind === 'external' && state === 'disabled' && externalIds.has(id))
        issues.push({ name: name ?? labels.get(id), reason: state })
    }
  }
  return issues
}

export async function getCallAgentPublishIssues(
  error: unknown,
  prompt: string,
): Promise<PublishIssue[]> {
  if (!(error instanceof ORPCError) || error.code !== 'bad_request') return []
  const details = zBadRequestError.safeParse(error.data).data?.details
  if (details?.reason !== 'invalid_call_agent_references') return []

  // If the optional checklist chunk cannot load, still report the original publication error.
  const checklist = await import('@dify/contracts/api/console/apps/zod.gen')
    .then(({ zCallAgentChecklistResponse }) => zCallAgentChecklistResponse)
    .catch(() => undefined)
  const report = checklist?.safeParse(details).data
  if (report?.status !== 'invalid') return []

  const labels = getPromptAgentReferences(prompt)
  const issues: PublishIssue[] = []
  for (const { reason, reference } of report.findings) {
    if (!reference || (reason !== 'not_configured' && reason !== 'disabled')) continue
    const id = reference.id.toLowerCase()
    issues.push({ name: reference.name ?? labels.get(id), reason })
  }
  return issues
}

export function showCallAgentPublishError(
  issues: PublishIssue[],
  t: TFunction<['agentV2', 'agentRoster']>,
) {
  const descriptions = issues.map(({ name, reason }) => {
    const label = name ?? t(($) => $['agentDetail.configure.callAgents.unknownAgent'])
    const status =
      reason === 'disabled'
        ? t(($) => $['external.filters.disabled'], { ns: 'agentRoster' })
        : t(($) => $['agentDetail.configure.publishError.notConfigured'])
    return `${label} · ${status}`
  })
  toast.error(
    t(($) => $['agentDetail.configure.publishError.title']),
    {
      description:
        descriptions.length === 1 ? (
          descriptions[0]
        ) : (
          <span className="whitespace-pre-line">{descriptions.join('\n')}</span>
        ),
    },
  )
}
