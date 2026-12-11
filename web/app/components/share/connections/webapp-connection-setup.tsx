'use client'

import type { ComponentProps } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  trackWebAppEvent,
  useWebAppEventTrackerReady,
} from '@/app/components/base/amplitude/web-app-event'
import { useWebAppEntry } from '../webapp-entry'
import ConnectionLoadState from './connection-load-state'
import RequiredConnectionSetup from './required-connection-setup'
import RequiredConnections from './required-connections'
import { useOptionalWebAppConnections } from './use-connections'

function PreflightImpression({ appId, appMode }: { appId: string; appMode: string }) {
  const trackerReady = useWebAppEventTrackerReady()
  const hasTrackedImpressionRef = useRef(false)

  useEffect(() => {
    if (!trackerReady || hasTrackedImpressionRef.current) return
    hasTrackedImpressionRef.current = true
    trackWebAppEvent('end_user_auth_preflight', {
      action: 'shown',
      app_id: appId,
      app_mode: appMode,
    })
  }, [appId, appMode, trackerReady])

  return null
}

export default function WebAppConnectionSetup({
  onStart,
  className,
  previewSize,
}: {
  onStart: () => void
  className?: string
  previewSize?: ComponentProps<typeof RequiredConnections>['size']
}) {
  const { t } = useTranslation(['share'])
  const state = useOptionalWebAppConnections()
  const entry = useWebAppEntry()
  if (!state || state.status === 'inactive') return null
  if (state.status === 'sign-in-required')
    return (
      <RequiredConnections
        connections={state.services}
        showSignIn={entry?.showSignIn ?? false}
        className={className}
        size={previewSize}
      />
    )

  const app =
    entry?.status === 'connections-pending' && entry.account === 'authenticated'
      ? entry.app
      : undefined
  const trackPreflight = (action: 'connect_clicked' | 'start_app_clicked') => {
    if (!app?.mode) return
    trackWebAppEvent('end_user_auth_preflight', {
      action,
      app_id: app.app_id,
      app_mode: app.mode,
    })
  }

  return (
    <div className={cn('space-y-6', className)}>
      {app?.mode && state.services.length > 0 && (
        <PreflightImpression key={app.app_id} appId={app.app_id} appMode={app.mode} />
      )}
      <RequiredConnectionSetup
        services={state.services}
        onConnect={state.onConnect}
        onConnectClick={() => trackPreflight('connect_clicked')}
        onConnectionChange={state.onConnectionChange}
        onReconnect={state.onReconnect}
        onReplace={state.onReplace}
        onRemove={state.onRemove}
        disabled={state.status !== 'ready'}
        isMutating={state.isMutating}
      />
      <ConnectionLoadState
        error={state.status === 'error' || state.preflight.status === 'error'}
        onRetry={
          state.status === 'error'
            ? state.retry
            : state.preflight.canRetry
              ? state.preflight.retry
              : undefined
        }
        onLoadMore={state.hasMoreConnections ? state.loadMoreConnections : undefined}
        loadingMore={state.isFetchingMoreConnections}
      />
      <Button
        variant="primary"
        size="large"
        disabled={!state.canRun || state.isMutating}
        loading={
          state.status === 'loading' || state.preflight.status === 'checking' || state.isMutating
        }
        onClick={() => {
          if (!state.canRun || state.isMutating) return
          trackPreflight('start_app_clicked')
          onStart()
        }}
      >
        {t(($) => $['connections.setup.startUsingApp'], { ns: 'share' })}
      </Button>
    </div>
  )
}
