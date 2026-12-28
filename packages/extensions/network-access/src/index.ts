import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import type { ComponentProps } from 'react'
import { createElement, lazy, Suspense } from 'react'
import { ipPoliciesAccountSettingTab } from './account-setting-tab'

const LazyAccessControlEntry = lazy(() =>
  import('./app-binding').then((m) => ({ default: m.AccessControlEntry })),
)

function AccessPointNetworkAccessSlot(props: ComponentProps<typeof LazyAccessControlEntry>) {
  return createElement(Suspense, { fallback: null }, createElement(LazyAccessControlEntry, props))
}

export const extension: DifyWebExtension = {
  id: 'network-access',
  accountSettingTabs: [ipPoliciesAccountSettingTab],
  slots: {
    'access-point.network-access': AccessPointNetworkAccessSlot,
  },
}
