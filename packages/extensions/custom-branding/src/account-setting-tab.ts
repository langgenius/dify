import type { AccountSettingTabExtension } from '@dify/web-sdk/extensions'
import { consoleQuery } from '@dify/web-sdk/console'
import { systemFeaturesQueryOptions } from '@dify/web-sdk/state'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createElement, lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'

const LazyCustomPage = lazy(() => import('./custom-page'))

function CustomBrandingTabPage() {
  return createElement(Suspense, { fallback: null }, createElement(LazyCustomPage))
}

export const customBrandingAccountSettingTab: AccountSettingTabExtension = {
  id: 'custom',
  afterTab: 'billing',
  useEntry: () => {
    const { t } = useTranslation(['customBranding'])
    const { data: enableReplaceWebAppLogo } = useQuery(
      consoleQuery.features.get.queryOptions({
        select: (features) => features.can_replace_logo,
      }),
    )
    const { data: deploymentEdition } = useSuspenseQuery({
      ...systemFeaturesQueryOptions(),
      select: (features) => features.deployment_edition,
    })

    return {
      visible: Boolean(enableReplaceWebAppLogo) || deploymentEdition === 'CLOUD',
      name: t(($) => $.custom, { ns: 'customBranding' }),
      iconClassName: 'i-ri-color-filter-line',
      activeIconClassName: 'i-ri-color-filter-fill',
    }
  },
  Component: CustomBrandingTabPage,
}
