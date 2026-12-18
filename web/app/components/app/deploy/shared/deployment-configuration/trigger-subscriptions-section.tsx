import type { TriggerSubscriptionSlot } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type {
  DeploymentConfigurationValues,
  DeploymentConfigurationValuesController,
} from './use-deployment-configuration-values'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { useGetLanguage } from '@/context/i18n'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { canFindTool } from '@/utils'
import { SectionHeading } from './section-heading'
import { triggerSubscriptionFieldId } from './utils/field-id'
import { selectedSubscriptionId } from './utils/workflow-deployment-input'

export function TriggerSubscriptionsSection({
  slots,
  className,
  selections,
  onChange,
}: {
  slots: TriggerSubscriptionSlot[]
  className: string
  selections: DeploymentConfigurationValues['triggerSubscriptions']
  onChange: DeploymentConfigurationValuesController['setTriggerSubscription']
}) {
  const { t } = useTranslation(['deployments', 'pluginTrigger'])
  const language = useGetLanguage()
  const { data: plugins } = useQuery(allTriggerPluginsQueryOptions())

  return (
    <section className={cn('flex flex-col gap-4 py-4', className)}>
      <SectionHeading
        title={t(($) => $['deployDrawer.triggerSubscriptions'])}
        description={t(($) => $['deployDrawer.triggerSubscriptionHint'])}
      />
      {slots.map((slot) => {
        const inputId = triggerSubscriptionFieldId(slot.node_id)
        const plugin =
          plugins?.find(({ id }) => canFindTool(id, slot.provider_id)) ??
          plugins?.find(({ name }) => name === slot.provider_name)
        const provider = plugin?.label[language] || slot.provider_name
        const event = plugin?.events.find(({ name }) => name === slot.event_name)
        const eventName = event?.label[language] || slot.event_name
        const empty = !slot.candidates.length
        const selectedId = selectedSubscriptionId(slot, selections)
        const placeholder = empty
          ? t(($) => $['deployDrawer.noSubscriptionCandidates'])
          : t(($) => $['subscription.selectPlaceholder'], { ns: 'pluginTrigger' })

        return (
          <Field key={slot.node_id} name={inputId}>
            <Select
              value={selectedId ?? null}
              onValueChange={(value) => {
                if (value) onChange(slot.node_id, value)
              }}
            >
              <div className="flex min-w-0 items-center gap-1 py-0.5">
                <PluginIdentityIcon
                  size={20}
                  src={plugin?.icon}
                  darkSrc={plugin?.icon_dark}
                  category="trigger"
                />
                <SelectLabel className="min-w-0 system-sm-medium wrap-anywhere text-text-primary">
                  {slot.title || eventName}
                </SelectLabel>
                <span className="min-w-0 system-xs-regular wrap-anywhere text-text-tertiary">
                  {provider}
                  {slot.title && slot.title !== eventName && ` / ${eventName}`}
                </span>
              </div>
              <SelectTrigger id={inputId} className="ps-2">
                <span className="flex min-w-0 grow items-center gap-1.5">
                  <StatusDot />
                  <SelectValue<string> className="text-text-secondary">
                    {(value) => {
                      const selected = slot.candidates.find(
                        (item) => item.subscription_id === value,
                      )
                      return selected
                        ? selected.display_name || selected.subscription_id
                        : placeholder
                    }}
                  </SelectValue>
                </span>
                <SelectIcon />
              </SelectTrigger>
              <SelectContent className="w-(--anchor-width) bg-components-panel-bg-blur backdrop-blur-[5px]">
                {empty ? (
                  <p className="p-3 system-sm-regular text-text-secondary">
                    {t(($) => $['deployDrawer.noSubscriptionCandidates'])}
                  </p>
                ) : (
                  <SelectGroup className="py-1">
                    <SelectGroupLabel>
                      {t(($) => $['deployDrawer.triggerSubscriptions'])}
                    </SelectGroupLabel>
                    {slot.candidates.map((candidate) => (
                      <SelectItem
                        key={candidate.subscription_id}
                        value={candidate.subscription_id}
                        className="h-8 gap-1.5 py-1 ps-3 pe-1 system-md-regular data-selected:bg-state-base-hover"
                      >
                        <span className="flex size-2 shrink-0 items-center justify-center">
                          <StatusDot size="small" />
                        </span>
                        <SelectItemText className="me-0 system-md-regular">
                          {candidate.display_name || candidate.subscription_id}
                        </SelectItemText>
                        <SelectItemIndicator />
                      </SelectItem>
                    ))}
                  </SelectGroup>
                )}
              </SelectContent>
            </Select>
            <FieldError />
          </Field>
        )
      })}
    </section>
  )
}
