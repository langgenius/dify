import type {
  AppImportListModeMismatchDetails,
  Import,
  PostAppsImportsData,
} from '@dify/contracts/api/console/apps/types.gen'
import type { AlertDialogProps } from '@langgenius/dify-ui/alert-dialog'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { safe } from '@orpc/client'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { createElement, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { usePluginDependencies } from '@/app/components/workflow/plugin-dependency/hooks'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import DSLImportWarningDescription from '@/features/dsl-import/warning-description'
import {
  resourceAccessConfigAvailable,
  systemFeaturesQueryOptions,
} from '@/features/system-features/client'
import { DSLImportStatus } from '@/models/app'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import { getErrorMessage } from '@/utils/error-message'
import { resolveImportedAppRedirectionTarget } from '@/utils/imported-app-redirection'

/** The list an import is for, Studio (`all`) or the Agents roster (`agent`); the server rejects an app it does not show. */
export type AppImportListMode = Extract<
  AppImportListModeMismatchDetails['list_mode'],
  'all' | 'agent'
>

type WithoutListMode<Body> = Body extends unknown ? Omit<Body, 'list_mode'> : never

/** A request body, or a local file: an `.ifpkg` package is uploaded, any other file is read as DSL. */
export type AppImportSource = WithoutListMode<PostAppsImportsData['body']> | File

/** Callbacks are captured when the import starts and reused if it completes after the version confirmation. */
export type AppImportCallbacks = {
  /** Runs once the app exists, before the success toast and the redirect. */
  onCompleted?: (response: Import) => void
  /** Runs when the import waits for the DSL version confirmation. */
  onPending?: () => void
  /** Runs when the import fails or the version confirmation is cancelled. */
  onAbandoned?: () => void
  redirect?: boolean
}

type PendingImport = {
  id: string
  versions: { importedVersion: string; systemVersion: string }
  callbacks: AppImportCallbacks
}

const toImportBody = async (
  source: AppImportSource,
  listMode: AppImportListMode | undefined,
): Promise<PostAppsImportsData['body']> => {
  const scope = listMode ? { list_mode: listMode } : {}
  if (!(source instanceof File)) return { ...source, ...scope }
  if (source.name.toLowerCase().endsWith('.ifpkg')) return { file: source, ...scope }
  return { mode: 'yaml-content', yaml_content: await source.text(), ...scope }
}

export function useAppImport({ listMode }: { listMode?: AppImportListMode } = {}) {
  const { t } = useTranslation(['app'], { useSuspense: false })
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { handleCheckPluginDependencies } = usePluginDependencies()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const importRequest = useMutation(
    consoleQuery.apps.imports.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const importMutation = useMutation({
    meta: { errorToast: false },
    mutationFn: async (source: AppImportSource) =>
      safe<Import, NonNullable<typeof importRequest.error>>(
        importRequest.mutateAsync({ body: await toImportBody(source, listMode) }),
      ),
  })
  const confirmMutation = useMutation(
    consoleQuery.apps.imports.byImportId.confirm.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const [versionConfirmDialog] = useState(() => createAlertDialogHandle<PendingImport>())
  const pendingImportRef = useRef<PendingImport | null>(null)

  const notifyFailure = (description?: string | null) =>
    toast.error(
      t(($) => $['newApp.appCreateFailed'], { ns: 'app' }),
      {
        description: description || undefined,
      },
    )

  const listModeMismatchMessage = (details?: AppImportListModeMismatchDetails) => {
    if (!details) return undefined
    return t(
      ($) =>
        $[
          details.app_mode === 'agent'
            ? 'newApp.importBelongsInAgents'
            : 'newApp.importBelongsInStudio'
        ],
      { ns: 'app' },
    )
  }

  const completeImport = async (response: Import, callbacks: AppImportCallbacks) => {
    const { status, app_id, app_mode, permission_keys } = response
    if (!app_id || !app_mode) {
      notifyFailure()
      callbacks.onAbandoned?.()
      return
    }

    callbacks.onCompleted?.(response)
    const message = t(
      ($) => $[status === DSLImportStatus.COMPLETED ? 'newApp.appCreated' : 'newApp.caution'],
      { ns: 'app' },
    )
    if (status === DSLImportStatus.COMPLETED) {
      toast.success(message)
    } else {
      toast.warning(message, {
        description: createElement(DSLImportWarningDescription, {
          warnings: response.warnings,
          fallback: t(($) => $['newApp.appCreateDSLWarning'], { ns: 'app' }),
        }),
      })
    }

    await handleCheckPluginDependencies(app_id)
    if (callbacks.redirect === false) return
    const redirection = await Promise.all([
      resolveImportedAppRedirectionTarget({ id: app_id, mode: app_mode, permission_keys }),
      queryClient.query(systemFeaturesQueryOptions()),
      queryClient.query(userProfileQueryOptions()),
    ]).catch(() => null)
    if (!redirection) return
    const [redirectionTarget, systemFeatures, { profile }] = redirection
    void navigate(
      getRedirectionPath(
        {
          ...redirectionTarget,
          maintainer: profile.id,
        },
        {
          currentUserId: profile.id,
          workspacePermissionKeys,
          appDeployEnabled: systemFeatures.enable_app_deploy === true,
          resourceAccessConfigAvailable: resourceAccessConfigAvailable(systemFeatures),
        },
      ),
    )
  }

  const startImport = async (source: AppImportSource, callbacks: AppImportCallbacks = {}) => {
    if (importMutation.isPending) return

    let result: Awaited<ReturnType<typeof importMutation.mutateAsync>>
    try {
      result = await importMutation.mutateAsync(source)
    } catch (error) {
      notifyFailure(getErrorMessage(error))
      callbacks.onAbandoned?.()
      return
    }
    const [error, response, isDefined] = result
    if (error) {
      notifyFailure(
        isDefined && error.code === 'app_import_list_mode_mismatch'
          ? listModeMismatchMessage(error.data.details)
          : getErrorMessage(error),
      )
      callbacks.onAbandoned?.()
      return
    }

    if (response.status === DSLImportStatus.PENDING) {
      const pending: PendingImport = {
        id: response.id,
        versions: {
          importedVersion: response.imported_dsl_version ?? '',
          systemVersion: response.current_dsl_version ?? '',
        },
        callbacks,
      }
      pendingImportRef.current = pending
      versionConfirmDialog.openWithPayload(pending)
      callbacks.onPending?.()
      return
    }
    if (response.status === DSLImportStatus.FAILED) {
      notifyFailure(response.error)
      callbacks.onAbandoned?.()
      return
    }
    await completeImport(response, callbacks)
  }

  const confirmPendingImport = async (payload?: PendingImport) => {
    const target = payload ?? pendingImportRef.current
    if (!target || confirmMutation.isPending) return

    let response: Import
    try {
      response = await confirmMutation.mutateAsync({ params: { import_id: target.id } })
    } catch (error) {
      notifyFailure(getErrorMessage(error))
      return
    }

    if (response.status === DSLImportStatus.FAILED) {
      notifyFailure(response.error)
      return
    }
    pendingImportRef.current = null
    versionConfirmDialog.close()
    await completeImport(response, target.callbacks)
  }

  return {
    startImport,
    isImporting: importMutation.isPending,
    /** Drops a pending version confirmation without reporting it as abandoned. */
    discardPendingImport: () => {
      pendingImportRef.current = null
      versionConfirmDialog.close()
    },
    /** Props for `DSLConfirmModal`. */
    versionConfirm: {
      handle: versionConfirmDialog,
      confirmLoading: confirmMutation.isPending,
      onConfirm: confirmPendingImport,
      onOpenChange: ((nextOpen, details) => {
        if (nextOpen) return
        const abandoned = pendingImportRef.current
        pendingImportRef.current = null
        if (details.reason !== 'imperative-action') abandoned?.callbacks.onAbandoned?.()
      }) satisfies AlertDialogProps<PendingImport>['onOpenChange'],
    },
  }
}
