import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { createElement, lazy, Suspense } from 'react'

const LazyZendesk = lazy(() => import('./zendesk').then((m) => ({ default: m.Zendesk })))
const LazyInSiteMessageNotification = lazy(() => import('./in-site-message/notification'))
const LazyZendeskConversationSync = lazy(() =>
  import('./zendesk-conversation-sync').then((m) => ({ default: m.ZendeskConversationSync })),
)

function ConsoleLayoutMountsSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyZendesk))
}

function ConsoleGlobalMountsSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyInSiteMessageNotification))
}

function ExternalServiceSyncSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyZendeskConversationSync))
}

export const extension: DifyWebExtension = {
  id: 'cloud-ops',
  openSupportChat: async (deploymentEdition) => {
    const { zendeskRuntime } = await import('./zendesk/runtime')
    await zendeskRuntime.open(deploymentEdition)
  },
  slots: {
    'console.layout.mounts': ConsoleLayoutMountsSlot,
    'console.global.mounts': ConsoleGlobalMountsSlot,
    'console.external-service-sync': ExternalServiceSyncSlot,
  },
}
