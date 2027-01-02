import type { ConsoleCallLogFile } from '@dify/contracts/api/console/apps/types.gen'
import { API_PREFIX } from '@/config'
import { consoleClient } from '@/service/console'

// Console attachment URLs require a session and CSRF header, including on GET.
// Only follow a viewer-authorized path and never derive a file ID from the reference.
export function getAgentCallFileLoader(file: ConsoleCallLogFile) {
  if (file.availability !== 'available' || !file.download_url) return
  const base = URL.parse(API_PREFIX, globalThis.location?.origin)
  if (!base) return
  const url = URL.parse(file.download_url, base)
  if (!url || url.origin !== base.origin) return

  const prefix = base.pathname.replace(/\/$/, '')
  const path = url.pathname.startsWith(`${prefix}/`)
    ? url.pathname.slice(prefix.length)
    : url.pathname.replace(/^\/console\/api\//, '/')
  const workflow =
    /^\/apps\/([^/]+)\/workflow-app-logs\/([^/]+)\/agent-calls\/([^/]+)\/files\/([^/]+)$/.exec(path)
  if (workflow) {
    const [, app_id, workflow_run_id, call_id, file_id] = workflow
    if (!app_id || !workflow_run_id || !call_id || !file_id) return
    return () =>
      consoleClient.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCalls.byCallId.files.byFileId.get(
        {
          params: { app_id, workflow_run_id, call_id, file_id },
        },
      )
  }
  const draft =
    /^\/apps\/([^/]+)\/workflows\/draft\/nodes\/([^/]+)\/last-run\/([^/]+)\/agent-calls\/([^/]+)\/files\/([^/]+)$/.exec(
      path,
    )
  if (draft) {
    const [, app_id, node, node_execution_id, call_id, file_id] = draft
    if (!app_id || !node || !node_execution_id || !call_id || !file_id) return
    return () =>
      consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls.byCallId.files.byFileId.get(
        {
          params: {
            app_id,
            node_id: decodeURIComponent(node),
            node_execution_id,
            call_id,
            file_id,
          },
        },
      )
  }
  const nested =
    /^\/agent\/([^/]+)\/logs\/agent-calls\/([^/]+)\/children\/([^/]+)\/files\/([^/]+)$/.exec(path)
  if (nested) {
    const [, agent_id, source_call_id, call_id, file_id] = nested
    if (!agent_id || !source_call_id || !call_id || !file_id) return
    return () =>
      consoleClient.agent.byAgentId.logs.agentCalls.bySourceCallId.children.byCallId.files.byFileId.get(
        {
          params: { agent_id, source_call_id, call_id, file_id },
        },
      )
  }
  const message =
    /^\/agent\/([^/]+)\/logs\/([^/]+)\/messages\/([^/]+)\/agent-calls\/([^/]+)\/files\/([^/]+)$/.exec(
      path,
    )
  if (message) {
    const [, agent_id, conversation_id, message_id, call_id, file_id] = message
    if (!agent_id || !conversation_id || !message_id || !call_id || !file_id) return
    return () =>
      consoleClient.agent.byAgentId.logs.byConversationId.messages.byMessageId.agentCalls.byCallId.files.byFileId.get(
        {
          params: { agent_id, conversation_id, message_id, call_id, file_id },
        },
      )
  }
}
