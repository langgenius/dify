import type { Collection } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  modelCredentialDialog,
  preloadModelCredentialDialog,
} from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import { modelProviderDetailsQueryOptions } from '@/app/components/header/account-setting/model-provider-page/query-options'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { selectBuiltinProviderTools } from '../utils/query-select'
import { DetailList, DetailSection } from './detail-section'
import ToolItem from './tool-item'

type ModelToolDetailProps = {
  collection: Collection
  onCredentialSaved?: () => void
}

export function ModelToolDetail({ collection, onCredentialSaved }: ModelToolDetailProps) {
  const { t } = useTranslation(['plugin', 'tools'])
  const isAuthed = collection.is_team_authorization
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const canOpenCredentialSettings = isAuthed ? canUseCredential : canCreateCredential
  const queryClient = useQueryClient()
  const { data: modelProvider } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions({
      select: (response) => response.data.find((provider) => provider.provider === collection.id),
    }),
  )
  const toolsQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.api.tools.get.queryOptions({
      input: { query: { provider: collection.name } },
      select: selectBuiltinProviderTools,
      meta: { errorToast: false },
    }),
  )

  const openCredentialSettings = async () => {
    if (!modelProvider) return

    preloadModelCredentialDialog()
    try {
      const response = await queryClient.query({
        ...modelProviderDetailsQueryOptions(),
        staleTime: 'static',
      })
      const provider = response.data.find((item) => item.provider === modelProvider.provider)
      if (!provider) return
      modelCredentialDialog.openWithPayload({
        type: 'provider-credential',
        provider,
        onSave: () => onCredentialSaved?.(),
      })
    } catch {
      // The query cache reports the failed provider lookup.
    }
  }

  return (
    <>
      <div className="-mx-4 border-b-[0.5px] border-divider-subtle" />
      <DetailSection query={toolsQuery}>
        {toolsQuery.data && (
          <>
            {isAuthed ? (
              <div className="mb-1 flex h-6 shrink-0 items-center justify-between system-sm-semibold-uppercase text-text-secondary">
                {t(($) => $['detailPanel.actionNum'], {
                  ns: 'plugin',
                  num: toolsQuery.data.length,
                  action: toolsQuery.data.length > 1 ? 'actions' : 'action',
                })}
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => void openCredentialSettings()}
                  disabled={!canOpenCredentialSettings}
                >
                  <StatusDot status="success" />
                  {t(($) => $['auth.authorized'], { ns: 'tools' })}
                </Button>
              </div>
            ) : (
              <div className="shrink-0">
                <div className="system-sm-semibold-uppercase text-text-secondary">
                  <span>
                    {t(($) => $.includeToolNum, {
                      ns: 'tools',
                      num: toolsQuery.data.length,
                      action: toolsQuery.data.length > 1 ? 'actions' : 'action',
                    }).toLocaleUpperCase()}
                  </span>
                  <span className="px-1">·</span>
                  <span className="text-util-colors-orange-orange-600">
                    {t(($) => $['auth.setup'], { ns: 'tools' }).toLocaleUpperCase()}
                  </span>
                </div>
                <Button
                  variant="primary"
                  className="my-3 w-full shrink-0"
                  onClick={() => void openCredentialSettings()}
                  disabled={!canOpenCredentialSettings}
                >
                  {t(($) => $['auth.unauthorized'], { ns: 'tools' })}
                </Button>
              </div>
            )}
            <DetailList>
              {toolsQuery.data.map((tool) => (
                <ToolItem key={tool.name} collection={collection} tool={tool} isBuiltIn={false} />
              ))}
            </DetailList>
          </>
        )}
      </DetailSection>
    </>
  )
}
