'use client'

import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { PluginCategoryEnum } from '@/app/components/plugins/types'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'

export type UninstallPluginDialogPayload = {
  installationId: string
  pluginName: string
  category: PluginCategoryEnum
  adjacentFocusTargets: HTMLElement[]
  deleted: boolean
}

type UninstallPluginDialogProps = Readonly<{
  handle: AlertDialogHandle<UninstallPluginDialogPayload>
  getFallbackFocus: () => HTMLElement | null
  onUninstalled: (category: PluginCategoryEnum) => void
}>

export function UninstallPluginDialog({
  handle,
  getFallbackFocus,
  onUninstalled,
}: UninstallPluginDialogProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const describeRequestError = useRequestErrorDescriber()
  const uninstallOptions = consoleQuery.workspaces.current.plugin.uninstall.post.mutationOptions({
    meta: { errorToast: false },
  })
  const uninstall = useMutation({
    ...uninstallOptions,
    mutationFn: async (input, context) => {
      const response = await uninstallOptions.mutationFn!(input, context)
      if (!response.success) throw new Error(t(($) => $['api.actionFailed'], { ns: 'common' }))
      return response
    },
  })

  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (!open && uninstall.isPending && details.reason !== 'imperative-action') details.cancel()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) uninstall.reset()
      }}
    >
      {({ payload }) => (
        <AlertDialogContent
          finalFocus={() => {
            if (!payload?.deleted) return true
            const target =
              payload.adjacentFocusTargets.find((element) => element.isConnected) ??
              getFallbackFocus()
            if (!target?.isConnected) return true
            target.focus({ preventScroll: true })
            return false
          }}
        >
          {payload && (
            <>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t(($) => $['action.delete'], { ns: 'plugin' })}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {t(($) => $['action.deleteContentLeft'], { ns: 'plugin' })}
                  <span className="system-md-semibold">{payload.pluginName}</span>
                  {t(($) => $['action.deleteContentRight'], { ns: 'plugin' })}
                </AlertDialogDescription>
              </AlertDialogHeader>
              {uninstall.isError && (
                <AlertDialogBody>
                  <p role="alert" className="system-sm-regular text-text-destructive">
                    {describeRequestError(
                      uninstall.error,
                      t(($) => $['api.actionFailed'], { ns: 'common' }),
                    )}
                  </p>
                </AlertDialogBody>
              )}
              <AlertDialogFooter>
                <AlertDialogCancelButton disabled={uninstall.isPending}>
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  loading={uninstall.isPending}
                  onClick={() => {
                    if (uninstall.isPending) return
                    uninstall.mutate(
                      {
                        body: {
                          plugin_installation_id: payload.installationId,
                          preserve_credentials: false,
                        },
                      },
                      {
                        onSuccess: () => {
                          payload.deleted = true
                          handle.close()
                          onUninstalled(payload.category)
                        },
                      },
                    )
                  }}
                >
                  {t(($) => $['operation.confirm'], { ns: 'common' })}
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </>
          )}
        </AlertDialogContent>
      )}
    </AlertDialog>
  )
}
