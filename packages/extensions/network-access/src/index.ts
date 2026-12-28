import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import type { ComponentProps } from 'react'
import { createElement, lazy, Suspense } from 'react'

const LazyIpPoliciesPage = lazy(() => import('./ip-policies-page'))
const LazyAccessControlEntry = lazy(() =>
  import('./app-binding').then((m) => ({ default: m.AccessControlEntry })),
)

function IpPoliciesSettingsSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyIpPoliciesPage))
}

function AccessPointNetworkAccessSlot(props: ComponentProps<typeof LazyAccessControlEntry>) {
  return createElement(Suspense, { fallback: null }, createElement(LazyAccessControlEntry, props))
}

export const extension: DifyWebExtension = {
  id: 'network-access',
  slots: {
    'settings.ip-policies': IpPoliciesSettingsSlot,
    'access-point.network-access': AccessPointNetworkAccessSlot,
  },
}
