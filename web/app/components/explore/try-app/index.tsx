'use client'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { DialogHandle, DialogProps } from '@langgenius/dify-ui/dialog'
import type { RefObject } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useQuery } from '@tanstack/react-query'
import { lazy, memo, Suspense, useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import TrialAppAccessBoundary from '@/features/app-access-error/trial-boundary'
import { consoleQuery } from '@/service/console'
import { TypeEnum } from './types'

const App = lazy(() => import('./app'))
const AppInfo = lazy(() => import('./app-info'))
const Preview = lazy(() => import('./preview'))

type ContentProps = {
  appId: RecommendedAppResponse['app_id']
  canTrial: RecommendedAppResponse['can_trial']
  categories?: RecommendedAppResponse['categories']
  templateName?: NonNullable<RecommendedAppResponse['app']>['name']
  templateMode?: NonNullable<RecommendedAppResponse['app']>['mode']
  canCreate?: boolean
  createButtonStepByStepTourTarget?: string
  onCreate: () => void
}

function TryAppContent({
  appId,
  canTrial,
  categories,
  templateName,
  templateMode,
  canCreate = true,
  createButtonStepByStepTourTarget,
  onCreate,
  detailTabRef,
}: ContentProps & { detailTabRef: RefObject<HTMLButtonElement | null> }) {
  const { t } = useTranslation(['common', 'explore'])
  const {
    data: appDetail,
    isLoading,
    isFetching,
    isFetchedAfterMount,
    errorUpdateCount,
    refetch,
  } = useQuery(
    consoleQuery.trialApps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    }),
  )
  const isAgent = templateMode === 'agent' || appDetail?.mode === 'agent'
  const composerQuery = useQuery(
    consoleQuery.trialApps.byAppId.agentComposer.get.queryOptions({
      input: { params: { app_id: appId } },
      enabled: isAgent,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    }),
  )
  const agentLoading = isAgent && composerQuery.isLoading && !composerQuery.isFetchedAfterMount
  // On reopen, the cache can hold an old error; show loading during this observer's first fetch.
  const hasLoadError =
    (!appDetail && (!isLoading || isFetchedAfterMount)) ||
    (isAgent &&
      !composerQuery.data &&
      (!composerQuery.isLoading || composerQuery.isFetchedAfterMount))
  const hasAgentPreview = isAgent && !!appDetail && !!composerQuery.data && !hasLoadError
  const isInitialLoading = !hasLoadError && ((isLoading && !isFetchedAfterMount) || agentLoading)
  const keepErrorForExit =
    hasLoadError || errorUpdateCount > 0 || composerQuery.errorUpdateCount > 0
  const isRetrying = isFetching || composerQuery.isFetching
  const retryLabelId = useId()

  const handleRetry = async () => {
    const results = await Promise.all([
      appDetail ? Promise.resolve(appDetail) : refetch().then((result) => result.data),
      ...(isAgent
        ? [
            composerQuery.data
              ? Promise.resolve(composerQuery.data)
              : composerQuery.refetch().then((result) => result.data),
          ]
        : []),
    ])
    if (results.every((result) => result !== undefined)) detailTabRef.current?.focus()
  }

  return (
    <>
      <DialogTitle className="sr-only">
        {templateName ?? appDetail?.name ?? t(($) => $['apps.title'], { ns: 'explore' })}
      </DialogTitle>
      <DialogClose
        render={
          <IconButton
            size="lg"
            variant="tertiary"
            className="absolute inset-e-2 top-2"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          >
            <span aria-hidden className="i-ri-close-line size-5" />
          </IconButton>
        }
      />
      <Tabs defaultValue={TypeEnum.DETAIL} className="flex h-full flex-col">
        <div className="flex shrink-0 ps-4 pe-10">
          <TabsList>
            <TabsTab ref={detailTabRef} value={TypeEnum.DETAIL} className="pt-2">
              <span className="system-md-semibold-uppercase">
                {t(($) => $['tryApp.tabHeader.detail'], { ns: 'explore' })}
              </span>
            </TabsTab>
            {canTrial && (
              <TabsTab
                value={TypeEnum.TRY}
                disabled={!appDetail || hasLoadError || agentLoading}
                className="pt-2"
              >
                <span className="system-md-semibold-uppercase">
                  {t(($) => $['tryApp.tabHeader.try'], { ns: 'explore' })}
                </span>
              </TabsTab>
            )}
            <TabsIndicator />
          </TabsList>
        </div>
        <div className="mt-2 flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto lg:flex-row lg:overflow-hidden">
          <TabsPanel
            value={TypeEnum.DETAIL}
            className={cn(
              '@container/agent-preview min-w-0 shrink-0 lg:min-h-0 lg:flex-1',
              hasAgentPreview ? 'h-auto' : 'h-[75dvh] lg:h-auto',
            )}
          >
            {isInitialLoading ? (
              <div className="flex h-full items-center justify-center">
                <LoadingPlaceholder />
              </div>
            ) : (
              <div className={cn('relative size-full', hasAgentPreview && 'max-lg:h-auto')}>
                {keepErrorForExit && (
                  <div
                    aria-hidden={!hasLoadError}
                    inert={!hasLoadError}
                    className={cn(
                      'absolute inset-0 flex flex-col items-center justify-center gap-5 transition-opacity duration-150 motion-reduce:transition-none',
                      hasLoadError ? 'opacity-100' : 'pointer-events-none opacity-0',
                    )}
                  >
                    <div className="flex flex-col items-center gap-5" role="alert">
                      <span className="flex size-12 items-center justify-center rounded-xl bg-background-body">
                        <span
                          aria-hidden
                          className="i-ri-error-warning-line size-6 text-text-tertiary"
                        />
                      </span>
                      <p className="title-xl-semi-bold text-text-primary">
                        {t(($) => $['tryApp.loadError'], { ns: 'explore' })}
                      </p>
                    </div>
                    <Button
                      variant="secondary-accent"
                      className="flex-row-reverse"
                      loading={isRetrying}
                      aria-labelledby={retryLabelId}
                      onClick={() => void handleRetry()}
                    >
                      <span id={retryLabelId}>
                        {isRetrying
                          ? t(($) => $['tryApp.retrying'], { ns: 'explore' })
                          : t(($) => $['operation.retry'], { ns: 'common' })}
                      </span>
                    </Button>
                  </div>
                )}
                {appDetail && !hasLoadError && (
                  <div className={cn('size-full', hasAgentPreview && 'max-lg:h-auto')}>
                    <Suspense
                      fallback={
                        <div className="flex h-full items-center justify-center">
                          <LoadingPlaceholder />
                        </div>
                      }
                    >
                      <Preview
                        appId={appId}
                        appDetail={appDetail}
                        agentComposer={composerQuery.data}
                      />
                    </Suspense>
                  </div>
                )}
              </div>
            )}
          </TabsPanel>
          {canTrial && (
            <TabsPanel
              value={TypeEnum.TRY}
              className="h-[75dvh] min-w-0 shrink-0 lg:h-auto lg:min-h-0 lg:flex-1"
            >
              {appDetail && !hasLoadError && !agentLoading && (
                <Suspense
                  fallback={
                    <div className="flex h-full items-center justify-center">
                      <LoadingPlaceholder />
                    </div>
                  }
                >
                  <App appId={appId} appDetail={appDetail} />
                </Suspense>
              )}
            </TabsPanel>
          )}
          {appDetail && !hasLoadError && !agentLoading && (
            <Suspense fallback={<div className="w-full shrink-0 lg:w-90" />}>
              <AppInfo
                className="h-auto w-full shrink-0 lg:h-full lg:w-90"
                appDetail={appDetail}
                appId={appId}
                canCreate={canCreate}
                categories={categories ?? []}
                createButtonStepByStepTourTarget={createButtonStepByStepTourTarget}
                onCreate={onCreate}
                agentComposer={composerQuery.data}
              />
            </Suspense>
          )}
        </div>
      </Tabs>
    </>
  )
}

type TryAppProps = Pick<DialogProps<RecommendedAppResponse>, 'open' | 'onOpenChange'> & {
  handle: DialogHandle<RecommendedAppResponse>
  /** Whether the previewed template may be created here; it may when omitted. */
  canCreate?: (app: RecommendedAppResponse) => boolean
  createButtonStepByStepTourTarget?: string
  onCreate: (app: RecommendedAppResponse) => void
}

function TryApp({
  handle,
  canCreate,
  createButtonStepByStepTourTarget,
  onCreate,
  open,
  onOpenChange,
}: TryAppProps) {
  const detailTabRef = useRef<HTMLButtonElement>(null)
  return (
    <Dialog<RecommendedAppResponse>
      handle={handle}
      open={open}
      onOpenChange={onOpenChange}
      disablePointerDismissal
    >
      {({ payload: app }) => (
        <DialogPortal>
          <DialogBackdrop />
          <DialogPopup
            initialFocus={detailTabRef}
            className="fixed inset-2 flex flex-col overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-2 shadow-xl"
          >
            {app && (
              <Suspense fallback={<LoadingPlaceholder className="h-full" />}>
                <TrialAppAccessBoundary
                  key={app.app_id}
                  appId={app.app_id}
                  onClose={() => handle.close()}
                >
                  <TryAppContent
                    appId={app.app_id}
                    canTrial={app.can_trial}
                    categories={app.categories}
                    templateName={app.app?.name}
                    templateMode={app.app?.mode}
                    canCreate={canCreate?.(app) ?? true}
                    createButtonStepByStepTourTarget={createButtonStepByStepTourTarget}
                    onCreate={() => onCreate(app)}
                    detailTabRef={detailTabRef}
                  />
                </TrialAppAccessBoundary>
              </Suspense>
            )}
          </DialogPopup>
        </DialogPortal>
      )}
    </Dialog>
  )
}
export default memo(TryApp)
