import type { Collection } from '../types'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { selectBuiltinProviderTools } from '../utils/query-select'
import { DetailList, DetailSection } from './detail-section'
import ToolItem from './tool-item'

export function BuiltInToolDetail({ collection }: { collection: Collection }) {
  const { t } = useTranslation(['plugin'])
  const toolsQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.tools.get.queryOptions({
      input: { params: { provider: collection.name } },
      select: selectBuiltinProviderTools,
      meta: { errorToast: false },
    }),
  )

  return (
    <>
      <div className="-mx-4 border-b-[0.5px] border-divider-subtle" />
      <DetailSection query={toolsQuery}>
        {toolsQuery.data && (
          <>
            {collection.is_team_authorization && (
              <div className="mb-1 flex h-6 shrink-0 items-center system-sm-semibold-uppercase text-text-secondary">
                {t(($) => $['detailPanel.actionNum'], {
                  ns: 'plugin',
                  num: toolsQuery.data.length,
                  action: toolsQuery.data.length > 1 ? 'actions' : 'action',
                })}
              </div>
            )}
            <DetailList>
              {toolsQuery.data.map((tool) => (
                <ToolItem key={tool.name} collection={collection} tool={tool} isBuiltIn />
              ))}
            </DetailList>
          </>
        )}
      </DetailSection>
    </>
  )
}
