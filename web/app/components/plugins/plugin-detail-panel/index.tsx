'use client'
import type { PluginDetail } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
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
    <Drawer
      open={!!detail}
      modal={false}
      disablePointerDismissal
      swipeDirection="right"
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setShownDetail(undefined)
      }}
    >
      <DrawerPortal>
        <DrawerViewport className="pointer-events-none">
          <DrawerPopup
            aria-label={shownDetail?.declaration.label[locale]}
            className={cn(
              'pointer-events-auto touch-auto justify-start bg-components-panel-bg! p-0! shadow-xl data-[swipe-direction=right]:top-2 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-[calc(100dvh-16px)] data-[swipe-direction=right]:w-100 data-[swipe-direction=right]:max-w-[calc(100vw-1rem)] data-[swipe-direction=right]:rounded-2xl',
            )}
          >
            <DrawerContent>
              {shownDetail && (
                <>
                  <DetailHeader
                    detail={shownDetail}
                    onUpdate={handleUpdate}
                    onHide={onHide}
                    canDeletePlugin={canDeletePlugin}
                    canUpdatePlugin={canUpdatePlugin}
                  />
                  <div className="grow overflow-y-auto">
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
                        {!!shownDetail.declaration.endpoint && (
                          <EndpointList detail={shownDetail} />
                        )}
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
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}

export default PluginDetailPanel
