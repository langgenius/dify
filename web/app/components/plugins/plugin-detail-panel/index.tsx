'use client'
import type { PluginDetail } from '@/app/components/plugins/types'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useCallback, useEffect, useState } from 'react'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { useGetLanguage } from '@/context/i18n'
import { ReadmeEntrance } from '../readme-panel/entrance'
import ActionList from './action-list'
import AgentStrategyList from './agent-strategy-list'
import DatasourceActionList from './datasource-action-list'
import DetailHeader from './detail-header'
import EndpointList from './endpoint-list'
import ModelList from './model-list'
import { usePluginStore } from './store'
import { SubscriptionList } from './subscription-list'
import { TriggerEventsList } from './trigger/event-list'

type Props = {
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  detail?: PluginDetail
  onUpdate: () => void
  onHide: () => void
}

const PluginDetailPanel = ({
  canDeletePlugin = true,
  canUpdatePlugin = true,
  detail,
  onUpdate,
  onHide,
}: Props) => {
  const handleUpdate = useCallback(
    (isDelete = false) => {
      if (isDelete) onHide()
      onUpdate()
    },
    [onHide, onUpdate],
  )

  const locale = useGetLanguage()
  const [shownDetail, setShownDetail] = useState(detail)
  if (detail && detail !== shownDetail) setShownDetail(detail)

  const { setDetail } = usePluginStore()

  useEffect(() => {
    setDetail(
      !shownDetail
        ? undefined
        : {
            plugin_id: shownDetail.plugin_id,
            provider: `${shownDetail.plugin_id}/${shownDetail.declaration.name}`,
            plugin_unique_identifier: shownDetail.plugin_unique_identifier || '',
            declaration: shownDetail.declaration,
            name: shownDetail.name,
            id: shownDetail.id,
          },
    )
  }, [shownDetail, setDetail])

  return (
    <Sheet
      open={!!detail}
      modal={false}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setShownDetail(undefined)
      }}
    >
      <SheetContent aria-label={shownDetail?.declaration.label[locale]} className="w-100">
        {shownDetail && (
          <>
            <DetailHeader
              detail={shownDetail}
              onUpdate={handleUpdate}
              onHide={onHide}
              canDeletePlugin={canDeletePlugin}
              canUpdatePlugin={canUpdatePlugin}
            />
            <div className="min-h-0 grow overflow-y-auto overscroll-contain">
              <div className="flex min-h-full flex-col">
                <div className="flex-1">
                  {shownDetail.declaration.category === PluginCategoryEnum.trigger && (
                    <>
                      <SubscriptionList pluginDetail={shownDetail} />
                      <TriggerEventsList />
                    </>
                  )}
                  {!!shownDetail.declaration.tool && <ActionList detail={shownDetail} />}
                  {!!shownDetail.declaration.agent_strategy && (
                    <AgentStrategyList detail={shownDetail} />
                  )}
                  {!!shownDetail.declaration.endpoint && <EndpointList detail={shownDetail} />}
                  {!!shownDetail.declaration.model && <ModelList detail={shownDetail} />}
                  {!!shownDetail.declaration.datasource && (
                    <DatasourceActionList detail={shownDetail} />
                  )}
                </div>
                <ReadmeEntrance pluginDetail={shownDetail} className="mt-auto" />
              </div>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}

export default PluginDetailPanel
