'use client'

import type { AccessPoint } from '@/models/app-access-point'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import Link from '@/next/link'

const ACCESS_POINT_ICON_CLASS_NAMES: Record<AccessPoint, string> = {
  mcp: 'i-custom-vender-integrations-mcp',
  serviceApi: 'i-custom-vender-knowledge-api-aggregate',
  trigger: 'i-custom-vender-integrations-trigger',
  webApp: 'i-ri-robot-2-line',
}

function useAccessPointLabels() {
  const { t: tAgent } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['navigation'])

  return {
    mcp: 'MCP',
    serviceApi: tAgent(($) => $['agentDetail.access.serviceApi.title']),
    trigger: tCommon(($) => $['settings.trigger'], { ns: 'navigation' }),
    webApp: tAgent(($) => $['agentDetail.access.webApp.title']),
  } satisfies Record<AccessPoint, string>
}

export function AccessPointIcon({
  active,
  accessPoint,
  href,
  paused = false,
}: {
  active: boolean
  accessPoint: AccessPoint
  href?: string
  paused?: boolean
}) {
  const { t } = useTranslation(['agentV2', 'deployments'])
  const labels = useAccessPointLabels()
  const status = active
    ? paused
      ? t(($) => $['studio.suspended'], { ns: 'deployments' })
      : t(($) => $['agentDetail.access.status.inService'])
    : t(($) => $['agentDetail.access.status.outOfService'])
  const label = `${labels[accessPoint]} · ${status}`
  const linkHref = active ? href : undefined
  const navigable = Boolean(linkHref)
  const triggerClassName = cn(
    'flex size-6 shrink-0 items-center justify-center rounded-md border border-divider-regular text-text-secondary shadow-xs outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
    active ? 'opacity-100' : 'opacity-30',
    navigable ? 'hover:bg-state-base-hover' : 'cursor-not-allowed',
  )
  const icon = (
    <span aria-hidden className={cn(ACCESS_POINT_ICON_CLASS_NAMES[accessPoint], 'size-3')} />
  )

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          linkHref ? (
            <Link href={linkHref} aria-label={label} className={triggerClassName}>
              {icon}
            </Link>
          ) : (
            <button type="button" aria-label={label} className={triggerClassName} disabled>
              {icon}
            </button>
          )
        }
      />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}
