'use client'

import type { EndUserApp } from '../model'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon, AppTypeLabel } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { webAppQuery } from '@/service/webapp'
import { getErrorMessage } from '@/utils/error-message'
import { getEndUserAppHref } from '../../app-link'

type Props = {
  app: EndUserApp
  authSession: number
}

export default function EndUserAppCard({ app, authSession }: Props) {
  const { t } = useTranslation(['app', 'common'])
  const context = { authSession }
  const favorite = useMutation(
    webAppQuery.me.apps.byAppId.favorite.put.mutationOptions({
      meta: { errorToast: false },
      context,
    }),
  )
  const unfavorite = useMutation(
    webAppQuery.me.apps.byAppId.favorite.delete.mutationOptions({
      meta: { errorToast: false },
      context,
    }),
  )
  const removeApp = useMutation(
    webAppQuery.me.apps.byAppId.delete.mutationOptions({
      meta: { errorToast: false },
      context,
    }),
  )
  const isTogglingFavorite = favorite.isPending || unfavorite.isPending
  const pending = isTogglingFavorite || removeApp.isPending
  const error = favorite.error ?? unfavorite.error ?? removeApp.error
  const resetErrors = () => {
    favorite.reset()
    unfavorite.reset()
    removeApp.reset()
  }

  return (
    <li className="relative flex min-w-0 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg pb-3 shadow-xs hover:bg-components-panel-on-panel-item-bg-hover">
      <div className="flex items-center gap-3 px-4 pt-4 pb-2">
        <div className="relative" aria-hidden="true">
          <AppIcon size="large" icon={app} decorative />
          <AppTypeIcon
            type={app.mode}
            wrapperClassName="absolute -inset-e-0.5 -bottom-0.5 size-4 rounded-md"
            className="size-3"
          />
        </div>
        <div className="flex min-w-0 flex-col gap-1 py-px">
          <h2 className="system-md-semibold text-text-secondary">
            <a
              href={getEndUserAppHref(app)}
              className="text-start wrap-anywhere outline-hidden after:absolute after:inset-0 after:rounded-xl focus-visible:after:outline-2 focus-visible:after:outline-offset-0 focus-visible:after:outline-state-accent-solid focus-visible:after:outline-solid"
            >
              {app.name}
            </a>
          </h2>
          <AppTypeLabel type={app.mode} className="system-2xs-medium text-text-tertiary" />
        </div>
      </div>
      <p className="min-h-10 grow px-4 py-1 system-xs-regular wrap-anywhere text-text-tertiary">
        {app.description}
      </p>
      <div className="flex min-h-9.5 items-center justify-end gap-1 px-4 pt-2">
        {app.connection_status === 'not_configured' && (
          <span className="me-auto flex min-w-0 items-center gap-1.5 system-xs-medium text-text-warning">
            <StatusDot status="warning" />
            <span className="min-w-0 wrap-anywhere">
              {t(($) => $['endUser.notConfigured'], { ns: 'app' })}
            </span>
          </span>
        )}
        <IconButton
          size="md"
          className="relative size-7"
          disabled={pending}
          focusableWhenDisabled
          aria-pressed={app.is_favorite}
          aria-label={
            app.is_favorite
              ? t(($) => $['endUser.unstarApp'], { ns: 'app', name: app.name })
              : t(($) => $['endUser.starApp'], { ns: 'app', name: app.name })
          }
          onClick={() => {
            resetErrors()
            if (app.is_favorite) unfavorite.mutate({ params: { app_id: app.id } })
            else favorite.mutate({ params: { app_id: app.id } })
          }}
        >
          <span
            className={cn(
              'size-4',
              isTogglingFavorite
                ? 'i-ri-loader-4-line animate-spin'
                : app.is_favorite
                  ? 'i-ri-star-fill text-util-colors-yellow-yellow-500'
                  : 'i-ri-star-line',
            )}
            aria-hidden="true"
          />
        </IconButton>
        <Menu>
          <MenuTrigger
            disabled={pending}
            render={
              <IconButton
                size="md"
                className="relative size-7"
                aria-label={t(($) => $['endUser.appActions'], { ns: 'app', name: app.name })}
              >
                <span
                  className={
                    removeApp.isPending
                      ? 'i-ri-loader-4-line size-4 animate-spin'
                      : 'i-ri-more-fill size-4'
                  }
                  aria-hidden="true"
                />
              </IconButton>
            }
          />
          <MenuContent className="min-w-54.5" side="bottom" align="end">
            <MenuItem
              disabled={pending}
              onClick={() => {
                resetErrors()
                removeApp.mutate({ params: { app_id: app.id } })
              }}
            >
              {t(($) => $['endUser.removeFromList'], { ns: 'app' })}
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
      {error && (
        <p role="alert" className="px-4 system-xs-regular text-text-destructive">
          {getErrorMessage(error) ?? t(($) => $['api.actionFailed'], { ns: 'common' })}
        </p>
      )}
    </li>
  )
}

export function EndUserAppCardSkeleton() {
  return (
    <div className="flex min-w-0 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg pb-3 shadow-xs">
      <div className="flex shrink-0 items-center gap-3 px-4 pt-4 pb-2">
        <Skeleton className="size-10 rounded-[10px]" />
        <div className="flex w-0 grow flex-col gap-1 py-px">
          <SkeletonText className="w-2/3 system-md-semibold" />
          <SkeletonText className="w-1/3 system-2xs-medium" />
        </div>
      </div>
      <div className="shrink-0 px-4 py-1">
        <SkeletonText className="w-full system-xs-regular" />
        <SkeletonText className="w-4/5 system-xs-regular" />
      </div>
      <div className="flex min-h-9.5 items-center justify-end gap-4 px-5.5 pt-2">
        <Skeleton className="size-4" />
        <Skeleton className="size-4" />
      </div>
    </div>
  )
}
