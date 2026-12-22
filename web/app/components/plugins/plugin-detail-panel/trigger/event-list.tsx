import type { TriggerEvent } from '@/app/components/plugins/types'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { triggerProviderInfoQueryOptions } from '@/service/trigger-queries'
import { usePluginStore } from '../store'
import { EventDetailContent } from './event-detail-drawer'

type TriggerEventCardProps = {
  eventInfo: TriggerEvent
}

const TriggerEventCard = ({ eventInfo }: TriggerEventCardProps) => {
  const { identity, description } = eventInfo
  const language = useLanguage()
  const titleId = useId()
  const descriptionId = useId()
  const title = identity.label?.[language] ?? identity.label?.en_US ?? ''
  const descriptionText = description?.[language] ?? description?.en_US ?? ''
  return (
    <SheetTrigger<TriggerEvent>
      payload={eventInfo}
      aria-labelledby={titleId}
      aria-describedby={descriptionText ? descriptionId : undefined}
      className="bg-components-panel-item-bg w-full rounded-xl border-[0.5px] border-components-panel-border-subtle px-4 py-3 text-start shadow-xs hover:bg-components-panel-on-panel-item-bg-hover"
    >
      <div id={titleId} className="pb-0.5 system-md-semibold text-text-secondary">
        {title}
      </div>
      <div id={descriptionId} className="line-clamp-2 system-xs-regular text-text-tertiary">
        {descriptionText}
      </div>
    </SheetTrigger>
  )
}

export const TriggerEventsList = () => {
  const { t } = useTranslation(['pluginTrigger'])
  const detail = usePluginStore((state) => state.detail)

  const { data: providerInfo } = useQuery(triggerProviderInfoQueryOptions(detail?.provider))
  const triggerEvents = providerInfo?.events || []

  if (!providerInfo || !triggerEvents.length) return null

  return (
    <div className="px-4 pt-2 pb-4">
      <div className="mb-1 py-1">
        <div className="mb-1 flex h-6 items-center justify-between system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $['events.actionNum'], {
            ns: 'pluginTrigger',
            num: triggerEvents.length,
            event: t(($) => $[`events.${triggerEvents.length > 1 ? 'events' : 'event'}`], {
              ns: 'pluginTrigger',
            }),
          })}
        </div>
      </div>
      <Sheet<TriggerEvent>>
        {({ payload }) => (
          <>
            <div className="flex flex-col gap-2">
              {triggerEvents.map((triggerEvent: TriggerEvent) => (
                <TriggerEventCard
                  key={`${detail?.plugin_id}${triggerEvent.identity?.name || ''}`}
                  eventInfo={triggerEvent}
                />
              ))}
            </div>
            <SheetContent className="w-100">
              {payload && <EventDetailContent eventInfo={payload} providerInfo={providerInfo} />}
            </SheetContent>
          </>
        )}
      </Sheet>
    </div>
  )
}
