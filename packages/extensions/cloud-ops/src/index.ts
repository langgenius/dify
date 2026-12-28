import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import type { ComponentProps } from 'react'
import { createElement, lazy, Suspense } from 'react'

const LazyZendesk = lazy(() => import('./zendesk').then((m) => ({ default: m.Zendesk })))
const LazyInSiteMessageNotification = lazy(() => import('./in-site-message/notification'))
const LazyZendeskConversationSync = lazy(() =>
  import('./zendesk-conversation-sync').then((m) => ({ default: m.ZendeskConversationSync })),
)
const LazySupportSidebarButton = lazy(() =>
  import('./support-sidebar-button').then((m) => ({ default: m.SupportSidebarButton })),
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

function MainNavSupportTriggerSlot(props: ComponentProps<typeof LazySupportSidebarButton>) {
  return createElement(Suspense, { fallback: null }, createElement(LazySupportSidebarButton, props))
}

export const extension: DifyWebExtension = {
  id: 'cloud-ops',
  slots: {
    'console.layout.mounts': ConsoleLayoutMountsSlot,
    'console.global.mounts': ConsoleGlobalMountsSlot,
    'console.external-service-sync': ExternalServiceSyncSlot,
    'main-nav.support-trigger': MainNavSupportTriggerSlot,
  },
}
