import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { parseAsStringLiteral, useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { HostedCreditsLedger } from '@/app/components/billing/hosted-credits/ledger'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import { UpdateSettingDialog } from '../update-setting-dialog'
import { canConfigureModelsAtom } from './atoms'
import { ModelProviderPageBody } from './model-provider-page-body'
import QuotaPanel from './provider-added-card/quota-panel'
import { useTrialCredits } from './provider-added-card/use-trial-credits'
import { SystemModelTrigger } from './system-model-selector/trigger'

type Props = {
  layout: (parts: { body: ReactNode; toolbar: ReactNode; heading?: ReactNode }) => ReactNode
  onSearchTextChange: (value: string) => void
  searchText: string
}

const usageView = parseAsStringLiteral(['usage'] as const)

function CreditsUsage() {
  const { data: summary } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
  )

  return (
    <>
      <QuotaPanel providers={summary?.data ?? []} />
      <HostedCreditsLedger />
    </>
  )
}

export default function ModelProviderPage({ layout, onSearchTextChange, searchText }: Props) {
  const { t } = useTranslation(['modelProvider', 'billing', 'navigation'])
  const [view, setView] = useQueryState('view', usageView)
  const isManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { meteredBalance } = useTrialCredits()
  const canViewUsage = isManager && !!meteredBalance
  const { canSetPluginPreferences } = usePluginSettingsAccess()
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)

  if (canViewUsage && view === 'usage') {
    return (
      <div className="relative flex min-h-0 flex-1 flex-col">
        {layout({
          heading: (
            <span className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-md text-text-tertiary hover:text-text-primary focus-visible:outline-2 focus-visible:outline-state-accent-solid"
                onClick={() => void setView(null)}
              >
                <span aria-hidden className="i-ri-arrow-left-line size-4 rtl:rotate-180" />
                {t(($) => $['settings.provider'], { ns: 'navigation' })}
              </button>
              <span aria-hidden className="text-text-quaternary">
                /
              </span>
              {t(($) => $['hostedCredits.usage'], { ns: 'billing' })}
            </span>
          ),
          body: <CreditsUsage />,
          toolbar: null,
        })}
      </div>
    )
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {layout({
        toolbar: (
          <div className="flex w-full items-center justify-between gap-3">
            <SearchInput
              className="w-50 shrink-0"
              placeholder={t(($) => $['modelProvider.searchModels'], { ns: 'modelProvider' })}
              value={searchText}
              onValueChange={onSearchTextChange}
            />
            <div className="flex shrink-0 items-center justify-end gap-2">
              {canConfigureModels && <SystemModelTrigger />}
              {canSetPluginPreferences && (
                <UpdateSettingDialog category={PluginCategoryEnum.model} />
              )}
            </div>
          </div>
        ),
        body: (
          <ModelProviderPageBody
            searchText={searchText}
            onViewUsage={
              canViewUsage ? () => void setView('usage', { history: 'push' }) : undefined
            }
          />
        ),
      })}
    </div>
  )
}
