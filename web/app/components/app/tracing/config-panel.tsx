'use client'

import type { ReactNode } from 'react'
import type { ConfigurableTracingProvider } from './providers'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldDescription } from '@langgenius/dify-ui/field'
import { PopoverTitle } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { Fragment, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { TracingIcon } from './tracing-icon'

export function TracingConfigPanel({
  enabled,
  readOnly,
  disabled,
  switchDescription,
  onEnabledChange,
  children,
}: {
  enabled: boolean
  readOnly?: boolean
  disabled?: boolean
  switchDescription?: string
  onEnabledChange: (enabled: boolean) => void
  children: ReactNode
}) {
  const { t } = useTranslation(['app'])
  const titleId = useId()

  return (
    <div className="max-h-[min(32rem,calc(100dvh-8rem))] w-105 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4 shadow-xl">
      <Field>
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <TracingIcon size="md" className="shrink-0 bg-util-colors-blue-brand-blue-brand-500" />
            <PopoverTitle id={titleId} className="title-2xl-semi-bold text-text-primary">
              {t(($) => $['tracing.tracing'])}
            </PopoverTitle>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <span className="flex items-center gap-1">
              <span className="flex size-3 items-center justify-center">
                <StatusDot status={enabled ? 'success' : 'disabled'} />
              </span>
              <span
                className={cn(
                  'system-xs-semibold-uppercase',
                  enabled ? 'text-util-colors-green-green-600' : 'text-text-tertiary',
                )}
              >
                {t(($) => $[enabled ? 'tracing.enabled' : 'tracing.disabled'])}
              </span>
            </span>
            <Tooltip disabled={!switchDescription}>
              <TooltipTrigger
                render={
                  <Switch
                    size="lg"
                    aria-labelledby={titleId}
                    checked={enabled}
                    readOnly={readOnly}
                    disabled={disabled}
                    onCheckedChange={onEnabledChange}
                  />
                }
              />
              <TooltipContent>{switchDescription}</TooltipContent>
            </Tooltip>
          </div>
        </div>
        {switchDescription && (
          <FieldDescription className="sr-only">{switchDescription}</FieldDescription>
        )}
      </Field>
      {children}
    </div>
  )
}

export function TracingProviderGroups({
  configured,
  available,
  renderProvider,
}: {
  configured: readonly ConfigurableTracingProvider[]
  available: readonly ConfigurableTracingProvider[]
  renderProvider: (provider: ConfigurableTracingProvider) => ReactNode
}) {
  const { t } = useTranslation(['app'])
  return [configured, available].flatMap((group, index) => {
    if (!group.length) return []
    const label =
      index === 0
        ? 'tracing.configProviderTitle.configured'
        : configured.length
          ? 'tracing.configProviderTitle.moreProviders'
          : 'tracing.configProviderTitle.notConfigured'

    return [
      <h4 key={index} className="mt-3 system-xs-medium-uppercase text-text-tertiary">
        {t(($) => $[label])}
      </h4>,
      ...group.map((provider) => <Fragment key={provider}>{renderProvider(provider)}</Fragment>),
    ]
  })
}
