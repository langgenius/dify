'use client'

import type { ComponentProps } from 'react'
import { ConfigureConnectionsDialogContent } from './configure-connections-dialog-content'
import { useWebAppConnections } from './use-connections'

export function WebAppConnectionDialogContent({
  finalFocus,
  isResponding = false,
}: Pick<ComponentProps<typeof ConfigureConnectionsDialogContent>, 'isResponding' | 'finalFocus'>) {
  const state = useWebAppConnections()

  return (
    <ConfigureConnectionsDialogContent
      finalFocus={finalFocus}
      services={state.services}
      onConnect={state.onConnect}
      onConnectionChange={state.onConnectionChange}
      onReconnect={state.onReconnect}
      onReplace={state.onReplace}
      onRemove={state.onRemove}
      isResponding={isResponding}
      isMutating={state.isMutating}
      disabled={state.status !== 'ready'}
      loadState={{
        loading: state.status === 'loading' || state.preflight.status === 'checking',
        error: state.status === 'error' || state.preflight.status === 'error',
        onRetry:
          state.status === 'error'
            ? state.retry
            : state.preflight.canRetry
              ? state.preflight.retry
              : undefined,
        onLoadMore: state.hasMoreConnections ? state.loadMoreConnections : undefined,
        loadingMore: state.isFetchingMoreConnections,
      }}
    />
  )
}
