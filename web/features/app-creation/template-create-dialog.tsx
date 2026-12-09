'use client'

import type { UpdateAppPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { DialogHandle, DialogProps } from '@langgenius/dify-ui/dialog'
import type { TrackCreateAppParams } from '@/utils/create-app-tracking'
import { zIconType } from '@dify/contracts/api/console/apps/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Suspense, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { AppMetadataForm } from '@/app/components/app/app-metadata'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getTemplateImportSource } from '@/app/components/explore/template-import'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getErrorMessage } from '@/utils/error-message'
import DSLConfirmModal from './dsl-version-confirm-dialog'
import { useAppImport } from './use-app-import'

export type TemplateCreatePayload = {
  app: RecommendedAppResponse
  /** Reports the created app under this source; shortcuts that create directly leave it out. */
  source?: TrackCreateAppParams['source']
  redirect?: boolean
}

type TemplateCreateDialogProps = Pick<DialogProps<TemplateCreatePayload>, 'onOpenChange'> & {
  handle: DialogHandle<TemplateCreatePayload>
  /** Decides from the template's current detail whether this entry may create it. */
  canCreateMode?: (mode: string) => boolean
  prefillDescription?: boolean
  onSubmit?: () => void
  onCompleted?: () => void
  /** Runs when the session ends without an app: dismissed, failed, or its version confirmation cancelled. */
  onAbandoned?: () => void
}

export function TemplateCreateDialog({
  handle,
  canCreateMode,
  prefillDescription = false,
  onSubmit,
  onCompleted,
  onAbandoned,
  onOpenChange,
}: TemplateCreateDialogProps) {
  const { t } = useTranslation(['app'], { useSuspense: false })
  const queryClient = useQueryClient()
  const appImport = useAppImport()
  const nameInputRef = useRef<HTMLInputElement>(null)
  const submission = useMutation({
    mutationFn: async ({
      payload: { app, source, redirect },
      body,
    }: {
      payload: TemplateCreatePayload
      body: UpdateAppPayload
    }) => {
      onSubmit?.()
      let detail
      try {
        detail = await queryClient.query(
          consoleQuery.explore.apps.byAppId.get.queryOptions({
            meta: { errorToast: false },
            input: { params: { app_id: app.app_id } },
          }),
        )
      } catch (error) {
        toast.error(getErrorMessage(error) ?? t(($) => $['newApp.appCreateFailed'], { ns: 'app' }))
        onAbandoned?.()
        return
      }
      if (canCreateMode && !canCreateMode(detail.mode)) {
        toast.error(t(($) => $['newApp.appCreateFailed'], { ns: 'app' }))
        onAbandoned?.()
        return
      }

      const { name, icon_type, icon, icon_background, description } = body
      await appImport.startImport(
        {
          ...getTemplateImportSource(detail),
          name,
          icon_type,
          icon,
          icon_background,
          description,
        },
        {
          onCompleted: (response) => {
            if (source)
              void trackCreateApp({
                source,
                templateId: app.app_id,
                appMode: response.app_mode ?? detail.mode,
              })
            handle.close()
            onCompleted?.()
          },
          onPending: () => handle.close(),
          onAbandoned,
          redirect,
        },
      )
    },
  })
  const isPending = submission.isPending

  return (
    <>
      <Dialog<TemplateCreatePayload>
        handle={handle}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          const dismissed = !open && details.reason !== 'imperative-action'
          if (dismissed && isPending) {
            details.cancel()
            return
          }
          onOpenChange?.(open, details)
          if (dismissed) onAbandoned?.()
        }}
      >
        {({ payload }) => (
          <DialogContent initialFocus={nameInputRef} backdropProps={{ forceRender: true }}>
            {payload && (
              <Suspense fallback={<LoadingPlaceholder className="py-10" />}>
                <AppMetadataForm
                  operation="create"
                  appDetail={{
                    name: payload.app.app?.name ?? '',
                    description: prefillDescription ? (payload.app.description ?? '') : '',
                    icon_type: zIconType.safeParse(payload.app.app?.icon_type).data ?? 'emoji',
                    icon: payload.app.app?.icon ?? null,
                    icon_background: payload.app.app?.icon_background,
                    icon_url: payload.app.app?.icon_url ?? null,
                  }}
                  nameInputRef={nameInputRef}
                  isPending={isPending}
                  onSubmit={(body) => {
                    if (!isPending) submission.mutate({ payload, body })
                  }}
                />
              </Suspense>
            )}
          </DialogContent>
        )}
      </Dialog>
      <DSLConfirmModal {...appImport.versionConfirm} backdropProps={{ forceRender: true }} />
    </>
  )
}
