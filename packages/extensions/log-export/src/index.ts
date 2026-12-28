import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import type { ComponentProps } from 'react'
import { createElement, lazy, Suspense } from 'react'

const LazyLogExportNotifications = lazy(() => import('./result-notifications'))
const LazyConversationLogExportDialog = lazy(() =>
  import('./dialogs/conversation-log-export-dialog').then((m) => ({
    default: m.ConversationLogExportDialog,
  })),
)
const LazyWorkflowLogExportDialog = lazy(() =>
  import('./dialogs/workflow-log-export-dialog').then((m) => ({
    default: m.WorkflowLogExportDialog,
  })),
)
const LazyAgentLogExportDialog = lazy(() =>
  import('./dialogs/agent-log-export-dialog').then((m) => ({
    default: m.AgentLogExportDialog,
  })),
)

function LogExportGlobalMountsSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyLogExportNotifications))
}

function ConversationLogExportSlot(props: ComponentProps<typeof LazyConversationLogExportDialog>) {
  return createElement(
    Suspense,
    { fallback: null },
    createElement(LazyConversationLogExportDialog, props),
  )
}

function WorkflowLogExportSlot(props: ComponentProps<typeof LazyWorkflowLogExportDialog>) {
  return createElement(
    Suspense,
    { fallback: null },
    createElement(LazyWorkflowLogExportDialog, props),
  )
}

function AgentLogExportSlot(props: ComponentProps<typeof LazyAgentLogExportDialog>) {
  return createElement(Suspense, { fallback: null }, createElement(LazyAgentLogExportDialog, props))
}

export const extension: DifyWebExtension = {
  id: 'log-export',
  slots: {
    'console.global.mounts': LogExportGlobalMountsSlot,
    'logs.conversation.export': ConversationLogExportSlot,
    'logs.workflow.export': WorkflowLogExportSlot,
    'logs.agent.export': AgentLogExportSlot,
  },
}
