'use client'
import type { UpdateAppPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { TrackCreateAppParams } from '@/utils/create-app-tracking'
import { zIconType } from '@dify/contracts/api/console/apps/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { noop, useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import dynamic from 'next/dynamic'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppMetadataForm } from '@/app/components/app/app-metadata'
import { getTemplateImportSource } from '@/app/components/explore/template-import'
import { EducationExpireNotice } from '@/app/education/expire-notice'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { useImportDSL } from '@/features/app-creation/use-import-dsl'
import { DSLImportMode } from '@/models/app'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleClient, consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getErrorMessage } from '@/utils/error-message'
import { hasPermission } from '@/utils/permission'
import { List } from './list'

const DSLConfirmModal = dynamic(
  () => import('@/features/app-creation/dsl-version-confirm-dialog'),
  {
    ssr: false,
  },
)
const TryApp = dynamic(() => import('@/app/components/explore/try-app'), { ssr: false })
const ImportFromMarketplaceTemplateModal = dynamic(
  () => import('./import-from-marketplace-template-modal'),
  { ssr: false },
)

const AppsContent = () => {
  const queryClient = useQueryClient()
  const { t } = useTranslation(['app'])
  const searchParams = useSearchParams()
  const { replace } = useRouter()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const templateId = searchParams.get('template-id')
  const templateDismissedRef = useRef(false)

  const [currApp, setCurrApp] = useState<RecommendedAppResponse | undefined>(undefined)
  const currentCreateAppModeRef = useRef<TrackCreateAppParams['appMode'] | null>(null)
  const currentCreateAppTrackingRef = useRef<Pick<
    TrackCreateAppParams,
    'source' | 'templateId'
  > | null>(null)
  const [isShowTryAppPanel, setIsShowTryAppPanel] = useState(false)
  const [hasOpenedTryApp, setHasOpenedTryApp] = useState(false)
  if (isShowTryAppPanel && currApp && !hasOpenedTryApp) setHasOpenedTryApp(true)
  const hideTryAppPanel = useCallback(() => {
    setIsShowTryAppPanel(false)
  }, [])
  const openTryAppPanel = useCallback(
    (app: RecommendedAppResponse) => {
      // Start the workflow request while the preview dialog's code and app details load.
      if (app.app?.mode === 'workflow' || app.app?.mode === 'advanced-chat') {
        void queryClient
          .query(
            consoleQuery.trialApps.byAppId.workflows.get.queryOptions({
              input: { params: { app_id: app.app_id } },
            }),
          )
          .catch(noop)
      }
      setCurrApp(app)
      setIsShowTryAppPanel(true)
    },
    [queryClient],
  )
  const [isShowCreateModal, setIsShowCreateModal] = useState(false)
  const createNameRef = useRef<HTMLInputElement>(null)

  const handleCreateLearnDify = (app: RecommendedAppResponse) => {
    if (!canCreateApp) return

    setCurrApp(app)

    setIsShowCreateModal(true)
  }

  const handleShowFromTryApp = useCallback(() => {
    if (!canCreateApp) return

    currentCreateAppTrackingRef.current = {
      source: 'studio_template_preview',
      templateId: currApp?.app_id,
    }

    setIsShowCreateModal(true)
  }, [canCreateApp, currApp?.app_id])
  const trackCurrentCreateApp = useCallback((appMode?: TrackCreateAppParams['appMode'] | null) => {
    const currentCreateAppTracking = currentCreateAppTrackingRef.current
    const resolvedAppMode = appMode ?? currentCreateAppModeRef.current
    if (!resolvedAppMode || !currentCreateAppTracking) return

    trackCreateApp({
      ...currentCreateAppTracking,
      appMode: resolvedAppMode,
    })
    currentCreateAppTrackingRef.current = null
    currentCreateAppModeRef.current = null
  }, [])

  const [showDSLConfirmModal, setShowDSLConfirmModal] = useState(false)
  const [hasOpenedDSLConfirm, setHasOpenedDSLConfirm] = useState(false)
  if (showDSLConfirmModal && !hasOpenedDSLConfirm) setHasOpenedDSLConfirm(true)
  const isTemplateModalOpen = Boolean(canCreateApp && templateId && !templateDismissedRef.current)
  const [retainedTemplateId, setRetainedTemplateId] = useState<string | null>(() =>
    isTemplateModalOpen ? templateId : null,
  )
  if (isTemplateModalOpen && templateId && templateId !== retainedTemplateId)
    setRetainedTemplateId(templateId)

  const handleCloseTemplateModal = useCallback(() => {
    templateDismissedRef.current = true
    const params = new URLSearchParams(searchParams.toString())
    params.delete('template-id')
    const query = params.toString()
    replace(query ? `?${query}` : window.location.pathname, { scroll: false })
  }, [searchParams, replace])

  const { handleImportDSL, handleImportDSLConfirm, versions, isFetching } = useImportDSL()

  const onConfirmDSL = useCallback(async () => {
    await handleImportDSLConfirm({
      onSuccess: (response) => {
        trackCurrentCreateApp(response.app_mode)
      },
    })
  }, [handleImportDSLConfirm, trackCurrentCreateApp])

  const handleMarketplaceTemplateConfirm = useCallback(
    async (dslContent: string) => {
      if (!canCreateApp) return

      currentCreateAppModeRef.current = null
      currentCreateAppTrackingRef.current = {
        source: 'external',
        templateId: templateId || undefined,
      }
      await handleImportDSL(
        {
          mode: DSLImportMode.YAML_CONTENT,
          yaml_content: dslContent,
        },
        {
          onSuccess: (response) => {
            trackCurrentCreateApp(response.app_mode)
            handleCloseTemplateModal()
          },
          onPending: () => {
            handleCloseTemplateModal()
            setShowDSLConfirmModal(true)
          },
        },
      )
    },
    [canCreateApp, handleImportDSL, handleCloseTemplateModal, templateId, trackCurrentCreateApp],
  )

  const onCreate = useCallback(
    async ({ name, icon_type, icon, icon_background, description }: UpdateAppPayload) => {
      if (!canCreateApp || !currApp) return

      hideTryAppPanel()

      try {
        const detail = await consoleClient.explore.apps.byAppId.get({
          params: { app_id: currApp.app_id },
        })
        currentCreateAppModeRef.current = detail.mode
        const payload = {
          ...getTemplateImportSource(detail),
          name,
          icon_type,
          icon,
          icon_background,
          description,
        }
        await handleImportDSL(payload, {
          onSuccess: (response) => {
            trackCurrentCreateApp(response.app_mode)
            setIsShowCreateModal(false)
          },
          onPending: () => {
            setIsShowCreateModal(false)
            setShowDSLConfirmModal(true)
          },
        })
      } catch (error) {
        toast.error(getErrorMessage(error) ?? t(($) => $['newApp.appCreateFailed'], { ns: 'app' }))
      }
    },
    [canCreateApp, currApp, handleImportDSL, hideTryAppPanel, trackCurrentCreateApp, t],
  )

  const submission = useMutation({ mutationFn: onCreate })
  const isCreatePending = submission.isPending || isFetching

  return (
    <>
      <EducationExpireNotice />
      <div className="relative flex h-0 shrink-0 grow flex-col overflow-hidden bg-background-body">
        <List onCreateLearnDify={handleCreateLearnDify} onTryLearnDify={openTryAppPanel} />
        {hasOpenedTryApp && currApp && (
          <TryApp
            open={isShowTryAppPanel}
            appId={currApp.app_id}
            canTrial={currApp.can_trial}
            categories={currApp.categories}
            templateName={currApp.app?.name}
            templateMode={currApp.app?.mode}
            onClose={hideTryAppPanel}
            onCreate={handleShowFromTryApp}
          />
        )}

        {hasOpenedDSLConfirm && (
          <DSLConfirmModal
            open={showDSLConfirmModal}
            versions={versions}
            onCancel={() => setShowDSLConfirmModal(false)}
            onConfirm={onConfirmDSL}
            confirmLoading={isFetching}
          />
        )}

        <Dialog
          open={isShowCreateModal}
          disablePointerDismissal
          onOpenChange={(open, details) => {
            if (!open && isCreatePending) details.cancel()
            else setIsShowCreateModal(open)
          }}
          onOpenChangeComplete={(open) => {
            if (!open && !submission.isPending) submission.reset()
          }}
        >
          <DialogContent initialFocus={createNameRef}>
            {currApp && (
              <AppMetadataForm
                operation="create"
                appDetail={{
                  name: currApp.app?.name ?? '',
                  description: '',
                  icon_type: zIconType.safeParse(currApp.app?.icon_type).data ?? 'emoji',
                  icon: currApp.app?.icon ?? null,
                  icon_background: currApp.app?.icon_background,
                  icon_url: currApp.app?.icon_url ?? null,
                }}
                nameInputRef={createNameRef}
                isPending={isCreatePending}
                error={submission.error?.message}
                onSubmit={(body) => {
                  if (!isCreatePending) submission.mutate(body)
                }}
              />
            )}
          </DialogContent>
        </Dialog>

        {retainedTemplateId && (
          <ImportFromMarketplaceTemplateModal
            open={isTemplateModalOpen}
            templateId={retainedTemplateId}
            onClose={handleCloseTemplateModal}
            onConfirm={handleMarketplaceTemplateConfirm}
          />
        )}
      </div>
    </>
  )
}

export function Apps() {
  return <AppsContent />
}
