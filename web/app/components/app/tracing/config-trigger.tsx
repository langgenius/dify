import type { ConfigurableTracingProvider } from './providers'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Separator } from '@langgenius/dify-ui/separator'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useTranslation } from 'react-i18next'
import providerIcons from './provider-icons.module.css'
import { tracingProviders } from './providers'
import { TracingIcon } from './tracing-icon'

const I18N_PREFIX = 'tracing'

export function TracingConfigTrigger({
  configured,
  enabled,
  provider,
  onAim,
}: {
  configured: boolean
  enabled: boolean
  provider: ConfigurableTracingProvider | null
  onAim?: () => void
}) {
  const { t } = useTranslation(['app'])
  const providerIconClassName = provider
    ? cn(providerIcons[provider], tracingProviders[provider].iconWidth)
    : undefined

  return (
    <PopoverTrigger
      onPointerEnter={onAim}
      onFocus={onAim}
      render={
        <Button className="h-auto gap-0 rounded-xl bg-background-default-lighter p-2 inset-ring-components-panel-border hover:bg-background-default-dodge" />
      }
    >
      {configured ? (
        <span className="flex items-center gap-2">
          <span className="sr-only">
            {t(($) => $['tracing.config'], { ns: 'app' })}
            {' · '}
            {t(($) => $['tracing.title'], { ns: 'app' })}
            {' · '}
            {provider && t(($) => $[`tracing.${provider}.title`], { ns: 'app' })}
            {' · '}
          </span>
          {providerIconClassName && (
            <span aria-hidden className="flex items-center ps-1 pe-2">
              <span className={cn(providerIconClassName, 'h-5')} />
            </span>
          )}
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
              {t(($) => $[`${I18N_PREFIX}.${enabled ? 'enabled' : 'disabled'}`], { ns: 'app' })}
            </span>
          </span>
          <Separator decorative orientation="vertical" className="ms-1 h-3.5" />
          <span aria-hidden className="flex size-6 items-center justify-center rounded-md">
            <span className="i-ri-equalizer-2-line size-4 text-text-tertiary" />
          </span>
        </span>
      ) : (
        <>
          <TracingIcon size="md" />
          <span className="mx-2 system-sm-semibold text-text-secondary">
            {t(($) => $[`${I18N_PREFIX}.title`], { ns: 'app' })}
          </span>
          <span className="rounded-md p-1">
            <span className="i-ri-equalizer-2-line size-4 text-text-tertiary" />
          </span>
          <Separator decorative orientation="vertical" className="mx-2 h-3.5" />
          <span className="rounded-md p-1">
            <span className="i-ri-arrow-down-double-line size-4 text-text-tertiary" />
          </span>
        </>
      )}
    </PopoverTrigger>
  )
}
