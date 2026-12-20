'use client'
import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { PopoverContentProps } from '@langgenius/dify-ui/popover'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import KeyValueItem from '../base/key-value-item'
import { PluginSidecarPanel } from './plugin-sidecar-panel'
import { PluginUpgradeBadge } from './plugin-upgrade-badge'
import { useOpenPluginPricing } from './use-open-plugin-pricing'

const i18nPrefix = 'debugInfo'

type DebugInfoProps = {
  iconOnly?: boolean
  popoverAlign?: PopoverContentProps['align']
  popoverSide?: PopoverContentProps['side']
  triggerClassName?: string
  triggerContent?: ReactNode
  triggerVariant?: ButtonProps['variant']
}

function deniesPluginDebugging(features: object) {
  return 'can_debug_plugin' in features && features.can_debug_plugin === false
}

function DebugInfo({
  iconOnly = false,
  popoverAlign = 'start',
  popoverSide = 'top',
  triggerClassName,
  triggerContent,
  triggerVariant = 'secondary',
}: DebugInfoProps) {
  const { t } = useTranslation(['plugin'])
  const openPricing = useOpenPluginPricing()
  const { data: system } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: debugEnabled } = useSuspenseQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) =>
        features.plugin_debug_enabled === true && !deniesPluginDebugging(features),
    }),
  )
  const title = t(($) => $[`${i18nPrefix}.title`], { ns: 'plugin' })
  const triggerClassNames = cn(
    !triggerClassName && 'size-full p-2 text-components-button-secondary-text',
    triggerClassName,
  )

  if (deniesPluginDebugging(system) || !debugEnabled) {
    if (system.deployment_edition !== 'CLOUD') return null

    return (
      <Button
        variant={triggerVariant}
        className={triggerClassNames}
        aria-label={iconOnly ? title : undefined}
        onClick={openPricing}
      >
        {triggerContent ??
          (iconOnly ? <span aria-hidden className="i-ri-bug-line size-4" /> : title)}
        <PluginUpgradeBadge />
      </Button>
    )
  }

  return (
    <DebugConnection
      iconOnly={iconOnly}
      popoverAlign={popoverAlign}
      popoverSide={popoverSide}
      title={title}
      triggerClassName={triggerClassNames}
      triggerContent={triggerContent}
      triggerVariant={triggerVariant}
    />
  )
}

function DebugConnection({
  iconOnly,
  popoverAlign,
  popoverSide,
  title,
  triggerClassName,
  triggerContent,
  triggerVariant,
}: DebugInfoProps & { title: string }) {
  const { t } = useTranslation(['plugin'])
  const docLink = useDocLink()
  const { data: info, isLoading } = useQuery(
    consoleQuery.workspaces.current.plugin.debuggingKey.get.queryOptions(),
  )
  if (isLoading) return null

  const trigger = triggerContent ?? <span aria-hidden className="i-ri-bug-line size-4" />
  if (!info) {
    if (iconOnly) {
      return (
        <IconButton aria-label={title} size="lg" disabled>
          <span aria-hidden="true" className="i-ri-bug-line size-4" />
        </IconButton>
      )
    }

    return (
      <Button variant={triggerVariant} className={triggerClassName} aria-label={title} disabled>
        {trigger}
      </Button>
    )
  }

  const maskedKey = info.key?.replace(/(.{8})(.*)(.{8})/, '$1********$3')
  return (
    <Popover>
      <PopoverTrigger
        render={
          iconOnly ? (
            <IconButton aria-label={title} size="lg">
              <span aria-hidden="true" className="i-ri-bug-line size-4" />
            </IconButton>
          ) : (
            <Button variant={triggerVariant} className={triggerClassName} aria-label={title}>
              {trigger}
            </Button>
          )
        }
      />
      <PopoverContent
        side={popoverSide}
        align={popoverAlign}
        className="border-0 bg-transparent p-0 shadow-none"
      >
        <PluginSidecarPanel
          title={title}
          footer={
            <div className="flex w-full shrink-0 flex-col items-start">
              <div className="flex w-full shrink-0 items-center justify-end gap-2 px-4 pt-2 pb-4">
                <div className="flex min-w-0 flex-1 items-center gap-1">
                  <TextLink
                    href={docLink(
                      '/develop-plugin/features-and-specs/plugin-types/remote-debug-a-plugin',
                    )}
                    target="_blank"
                    className="system-xs-regular"
                  >
                    {t(($) => $[`${i18nPrefix}.viewDocs`], { ns: 'plugin' })}
                  </TextLink>
                </div>
              </div>
            </div>
          }
        >
          <div className="flex w-full shrink-0 flex-col items-start justify-center gap-1 px-4 py-2">
            <KeyValueItem label="Port" value={`${info.host}:${info.port}`} />
            <KeyValueItem
              label="Key"
              value={info.key || ''}
              maskedValue={maskedKey}
              valueMaxWidthClassName="max-w-[224px]"
            />
          </div>
        </PluginSidecarPanel>
      </PopoverContent>
    </Popover>
  )
}

export default DebugInfo
