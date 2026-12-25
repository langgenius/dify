import type {
  CallAgentChecklistResponse,
  PublicationFindingResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { Node } from '../types'
import type { ChecklistItem } from './use-checklist'
import {
  zCallAgentChecklistResponse,
  zErrorResponse,
} from '@dify/contracts/api/console/apps/zod.gen'
import { ORPCError } from '@orpc/client'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import isDeepEqual from 'fast-deep-equal'
import { useAtomValue } from 'jotai'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { editorResourceAtom } from '../editor-resource/state'
import { hasValidAgentBinding, isAgentV2NodeData } from '../nodes/agent-v2/types'
import { useWorkflowStore } from '../store/workflow'
import { BlockEnum } from '../types'

function getCallAgentPublishReport(error: unknown) {
  if (!(error instanceof ORPCError)) return
  const details = zErrorResponse.safeParse(error.data).data?.details
  if (details?.reason !== 'invalid_call_agent_references' && details?.reason !== 'check_incomplete')
    return
  const report = zCallAgentChecklistResponse.safeParse(details).data
  if (report && report.status !== 'valid') return report
  return { status: 'incomplete', findings: [] } satisfies CallAgentChecklistResponse
}

function checkStatus(report?: CallAgentChecklistResponse) {
  if (
    !report ||
    report.status === 'incomplete' ||
    (report.status === 'invalid' && !report.findings.length) ||
    report.findings.some((f) => f.reason === 'check_incomplete' || f.fix.kind === 'retry')
  )
    return 'incomplete'
  return report.status === 'valid' && !report.findings.length ? 'valid' : 'invalid'
}

// Subscribe once in the shared checklist, independently of the publisher's query observer.
export function useRefreshOnAgentBindingChange() {
  const resource = useAtomValue(editorResourceAtom)
  const client = useQueryClient()
  const store = useWorkflowStore()
  useEffect(() => {
    if (resource.kind !== 'app') return
    const key = consoleQuery.apps.byAppId.workflows.draft.callAgentChecklist.get.queryKey({
      input: { params: { app_id: resource.appId } },
    })
    return store.subscribe((state, previous) => {
      if (!isDeepEqual(state.syncedAgentBindings, previous.syncedAgentBindings))
        void invalidateQueryKeys(client, [key])
    })
  }, [client, resource, store])
}

// Publication checks are shared by the header and publisher, but do not gate test runs.
export function useCallAgentChecklist(nodes: Node[]) {
  const resource = useAtomValue(editorResourceAtom)
  const client = useQueryClient()
  const appId =
    resource.kind === 'app' &&
    nodes.some(({ data }) => isAgentV2NodeData(data) && hasValidAgentBinding(data))
      ? resource.appId
      : undefined
  const options = consoleQuery.apps.byAppId.workflows.draft.callAgentChecklist.get.queryOptions({
    input: appId ? { params: { app_id: appId } } : skipToken,
    retry: false,
    meta: { errorToast: false },
  })
  const query = useQuery(options)
  const report = appId && query.isSuccess && !query.isFetching ? query.data : undefined
  const status = !appId
    ? 'valid'
    : query.isPending || query.isFetching
      ? 'checking'
      : checkStatus(report)

  async function recheck() {
    if (!appId) return true
    try {
      const result = await query.refetch({ throwOnError: true })
      return result.isSuccess && !result.isFetching && checkStatus(result.data) === 'valid'
    } catch {
      // A cancelled or failed refresh cannot authorize a publish from cached data.
      return false
    }
  }

  async function acceptPublishError(error: unknown) {
    const rejection = getCallAgentPublishReport(error)
    if (!appId || !rejection) return false
    // The commit-time check supersedes any earlier read, including a valid preflight.
    await client.cancelQueries({ queryKey: options.queryKey, exact: true })
    client.setQueryData(options.queryKey, rejection)
    return true
  }

  const findings = useCallAgentMessages(report)
  return { status, findings, recheck, acceptPublishError }
}

function useCallAgentMessages(report?: CallAgentChecklistResponse) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'workflowAgent'])
  if (!report?.findings.length) return []
  const reasons = {
    deleted: t(($) => $['agentDetail.configure.callAgents.status.deleted']),
    disabled: t(($) => $['external.filters.disabled'], { ns: 'agentRoster' }),
    forbidden: t(($) => $['agentDetail.configure.callAgents.status.forbidden']),
    not_connected: t(($) => $['agentDetail.configure.callAgents.status.notConnected']),
    unpublished: t(($) => $['agentDetail.configure.callAgents.status.unpublished']),
    not_configured: t(($) => $['agentDetail.configure.publishError.notConfigured']),
  }
  const findings: (Pick<
    PublicationFindingResponse,
    'node_id' | 'node_title' | 'can_edit' | 'fix'
  > & { message: string })[] = []
  for (const finding of report.findings) {
    const { reference, reason, fix } = finding
    if (reason === 'check_incomplete' || fix.kind === 'retry') continue
    const name = reason === 'forbidden' ? undefined : reference?.name?.trim()
    const label = name || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])
    const message = `${label} · ${reasons[reason]}`
    findings.push({
      node_id: finding.node_id,
      node_title: finding.node_title,
      can_edit: finding.can_edit,
      fix,
      message:
        fix.kind === 'contact_maintainer'
          ? `${message} · ${t(($) => $['nodes.agent.checklist.contactMaintainer'], { ns: 'workflowAgent' })}`
          : message,
    })
  }
  return findings
}

export function withCallAgentFindings(
  items: ChecklistItem[],
  nodes: Node[],
  findings: ReturnType<typeof useCallAgentMessages>,
) {
  if (!findings.length) return items
  const groups = new Map(items.map((item) => [item.id, item]))
  const byId = new Map(nodes.map((node) => [node.id, node]))
  for (const finding of findings) {
    const { fix, can_edit } = finding
    const id = finding.node_id ?? fix.node_id ?? ''
    const node = byId.get(id)
    const item = groups.get(id) ?? {
      id,
      type: BlockEnum.AgentV2,
      title: node?.data.title ?? finding.node_title ?? id,
      canNavigate: !!node,
      errorMessages: [],
    }
    groups.set(id, {
      ...item,
      errorMessages: [...item.errorMessages, finding.message],
      ...(can_edit && fix.kind === 'workflow_node' && { openInlineAgentPanel: true }),
      ...(can_edit && fix.kind === 'agent_config' && fix.agent_id && { editAgentId: fix.agent_id }),
    })
  }
  return [...groups.values()]
}
