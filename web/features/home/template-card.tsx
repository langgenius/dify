'use client'

import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import AppIcon from '@/app/components/base/app-icon'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

function TemplateCardLayout({
  action,
  className,
  description,
  icon,
  mode,
  name,
}: {
  action?: ReactNode
  className?: string
  description: ReactNode
  icon: ReactNode
  mode: ReactNode
  name: ReactNode
}) {
  return (
    <li
      className={cn(
        'group relative isolate col-span-1 flex h-35.5 flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 text-start shadow-xs shadow-shadow-shadow-3',
        className,
      )}
    >
      {action}
      <div className="flex shrink-0 items-center gap-3 px-4 pt-4 pb-2">
        <div className="relative shrink-0">{icon}</div>
        <div className="flex w-0 grow flex-col gap-1 py-px">
          <div className="flex items-center system-md-semibold text-text-secondary">{name}</div>
          <div className="flex items-center system-2xs-medium-uppercase text-text-tertiary">
            {mode}
          </div>
        </div>
      </div>
      <div className="flex shrink-0 items-start px-4 py-1">
        <div className="min-h-8 min-w-0 flex-1 system-xs-regular text-text-tertiary">
          {description}
        </div>
      </div>
    </li>
  )
}

export function TemplateCardSkeleton() {
  return (
    <TemplateCardLayout
      icon={<Skeleton className="size-10 rounded-[10px]" />}
      name={<SkeletonText className="w-3/5" />}
      mode={<SkeletonText className="w-16" />}
      description={
        <>
          <SkeletonText className="w-full" />
          <SkeletonText className="w-4/5" />
        </>
      }
    />
  )
}

type TemplateCardProps = {
  app: RecommendedAppResponse
  canCreate: boolean
  onCreate: () => void
  onTry: (app: RecommendedAppResponse) => void
}

export function TemplateCard({ app, canCreate, onCreate, onTry }: TemplateCardProps) {
  const { t } = useTranslation(['app', 'explore'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const nameId = useId()
  const actionDescriptionId = useId()
  const descriptionId = useId()
  const appBasicInfo = app.app
  const appName = appBasicInfo?.name ?? ''
  const appMode = appBasicInfo?.mode ?? ''

  const canViewApp = deploymentEdition === 'CLOUD'
  const isClickable = canViewApp || canCreate
  const handleTryApp = () => {
    trackEvent('preview_template', {
      template_id: app.app_id,
      template_name: appName,
      template_mode: appMode,
      template_categories: app.categories ?? [],
      page: 'explore',
    })
    onTry(app)
  }
  const handleCardClick = () => {
    if (canViewApp) {
      handleTryApp()
      return
    }

    if (canCreate) onCreate()
  }

  return (
    <TemplateCardLayout
      className={isClickable ? 'cursor-pointer' : undefined}
      action={
        isClickable && (
          <button
            type="button"
            className="absolute inset-0 z-10 appearance-none rounded-xl border-0 bg-transparent p-0 outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            aria-labelledby={nameId}
            aria-describedby={
              app.description ? `${actionDescriptionId} ${descriptionId}` : actionDescriptionId
            }
            onClick={handleCardClick}
          >
            <span id={actionDescriptionId} className="sr-only">
              {canViewApp
                ? t(($) => $['appCard.try'], { ns: 'explore' })
                : t(($) => $['tryApp.createFromSampleApp'], { ns: 'explore' })}
            </span>
          </button>
        )
      }
      icon={
        <>
          <AppIcon size="large" icon={appBasicInfo} />
          <AppTypeIcon
            wrapperClassName="absolute -inset-e-0.5 -bottom-0.5 size-4 rounded-sm border-components-panel-on-panel-item-bg shadow-sm"
            className="size-3"
            type={appMode}
          />
        </>
      }
      name={
        <div id={nameId} className="truncate" title={appName}>
          {appName}
        </div>
      }
      mode={
        <>
          {appMode === 'advanced-chat' && (
            <div className="truncate">
              {t(($) => $['types.advanced'], { ns: 'app' }).toUpperCase()}
            </div>
          )}
          {appMode === 'chat' && (
            <div className="truncate">
              {t(($) => $['types.chatbot'], { ns: 'app' }).toUpperCase()}
            </div>
          )}
          {(appMode === 'agent-chat' || appMode === 'agent') && (
            <div className="truncate">
              {t(($) => $['types.agent'], { ns: 'app' }).toUpperCase()}
            </div>
          )}
          {appMode === 'workflow' && (
            <div className="truncate">
              {t(($) => $['types.workflow'], { ns: 'app' }).toUpperCase()}
            </div>
          )}
          {appMode === 'completion' && (
            <div className="truncate">
              {t(($) => $['types.completion'], { ns: 'app' }).toUpperCase()}
            </div>
          )}
        </>
      }
      description={
        <div id={descriptionId} className="line-clamp-2">
          {app.description}
        </div>
      }
    />
  )
}
