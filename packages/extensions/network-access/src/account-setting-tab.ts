import type { AccountSettingTabExtension } from '@dify/web-sdk/extensions'
import { useAtomValue } from 'jotai'
import { createElement, lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { canReadNetworkAccessAtom } from './permissions'

const LazyIpPoliciesPage = lazy(() => import('./ip-policies-page'))

function IpPoliciesTabPage() {
  return createElement(Suspense, { fallback: null }, createElement(LazyIpPoliciesPage))
}

export const ipPoliciesAccountSettingTab: AccountSettingTabExtension = {
  id: 'ip-policies',
  afterTab: 'roles-and-permissions',
  useEntry: () => {
    const { t } = useTranslation(['common'])
    const visible = useAtomValue(canReadNetworkAccessAtom)
    return {
      visible,
      name: t(($) => $['settings.ipPolicies'], { ns: 'common' }),
      iconClassName: 'i-ri-shield-keyhole-line',
      activeIconClassName: 'i-ri-shield-keyhole-fill',
    }
  },
  Component: IpPoliciesTabPage,
}
