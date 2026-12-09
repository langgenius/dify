'use client'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { TemplateCreatePayload } from '@/features/app-creation/template-create-dialog'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { noop, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import dynamic from 'next/dynamic'
import { useCallback, useRef, useState } from 'react'
import TryApp from '@/app/components/explore/try-app'
import { EducationExpireNotice } from '@/app/education/expire-notice'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { TemplateCreateDialog } from '@/features/app-creation/template-create-dialog'
import { useAppImport } from '@/features/app-creation/use-app-import'
import { DSLImportMode } from '@/models/app'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { hasPermission } from '@/utils/permission'
import { List } from './list'

const DSLConfirmModal = dynamic(
  () => import('@/features/app-creation/dsl-version-confirm-dialog'),
  {
    ssr: false,
  },
)
const ImportFromMarketplaceTemplateModal = dynamic(
  () => import('./import-from-marketplace-template-modal'),
  { ssr: false },
)

const AppsContent = () => {
  const queryClient = useQueryClient()
  const searchParams = useSearchParams()
  const { replace } = useRouter()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const templateId = searchParams.get('template-id')
  const templateDismissedRef = useRef(false)

  const [createHandle] = useState(() => createDialogHandle<TemplateCreatePayload>())
  const [previewHandle] = useState(() => createDialogHandle<RecommendedAppResponse>())
  const openPreview = (app: RecommendedAppResponse) => {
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
    previewHandle.openWithPayload(app)
  }
  const createLearnDify = (app: RecommendedAppResponse) => {
    if (canCreateApp) createHandle.openWithPayload({ app })
  }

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

  const appImport = useAppImport()

  const handleMarketplaceTemplateConfirm = async (dslContent: string) => {
    if (!canCreateApp) return

    await appImport.startImport(
      {
        mode: DSLImportMode.YAML_CONTENT,
        yaml_content: dslContent,
      },
      {
        onCompleted: (response) => {
          if (response.app_mode)
            trackCreateApp({
              source: 'external',
              templateId: templateId || undefined,
              appMode: response.app_mode,
            })
          handleCloseTemplateModal()
        },
        onPending: handleCloseTemplateModal,
      },
    )
  }

  return (
    <>
      <EducationExpireNotice />
      <div className="relative flex h-0 shrink-0 grow flex-col overflow-hidden bg-background-body">
        <List onCreateLearnDify={createLearnDify} onTryLearnDify={openPreview} />
        <TryApp
          handle={previewHandle}
          onCreate={(app) => {
            if (canCreateApp)
              createHandle.openWithPayload({ app, source: 'studio_template_preview' })
          }}
        />

        <DSLConfirmModal {...appImport.versionConfirm} />
        <TemplateCreateDialog handle={createHandle} onSubmit={() => previewHandle.close()} />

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
