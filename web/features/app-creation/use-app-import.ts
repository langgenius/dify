import type {
  AppImportPayload,
  Import,
  PostAppsImportsData,
} from '@dify/contracts/api/console/apps/types.gen'
import { isDefinedError, ORPCError } from '@orpc/client'
import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { createElement, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { usePluginDependencies } from '@/app/components/workflow/plugin-dependency/hooks'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import DSLImportWarningDescription from '@/features/dsl-import/warning-description'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { DSLImportStatus } from '@/models/app'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getRedirection } from '@/utils/app-redirection'
import { getErrorMessage } from '@/utils/error-message'
import { resolveImportedAppRedirectionTarget } from '@/utils/imported-app-redirection'

/** A request body, or a local file: an `.ifpkg` package is uploaded, any other file is read as DSL. */
export type AppImportSource = PostAppsImportsData['body'] | File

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
  open: boolean
}

/** Where the imported app must appear: the server rejects Agents in Studio and other apps in the roster. */
export type AppImportDestination = NonNullable<AppImportPayload['destination']>

const toImportBody = async (
  source: AppImportSource,
  destination: AppImportDestination | undefined,
): Promise<PostAppsImportsData['body']> => {
  const scope = destination ? { destination } : {}
  if (!(source instanceof File)) return { ...source, ...scope }
  if (source.name.toLowerCase().endsWith('.ifpkg')) return { file: source, ...scope }
  return { mode: 'yaml-content', yaml_content: await source.text(), ...scope }
}

const isDestinationMismatch = (error: unknown) =>
  error instanceof ORPCError &&
  isDefinedError(error) &&
  error.code === 'app_import_destination_mismatch'

export function useAppImport({ destination }: { destination?: AppImportDestination } = {}) {
  const { t } = useTranslation(['app'])
  const { push } = useRouter()
  const { handleCheckPluginDependencies } = usePluginDependencies()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const importRequest = useMutation(
    consoleQuery.apps.imports.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const importMutation = useMutation({
    meta: { errorToast: false },
    mutationFn: async (source: AppImportSource) =>
      importRequest.mutateAsync({ body: await toImportBody(source, destination) }),
  })
  const confirmMutation = useMutation(
    consoleQuery.apps.imports.byImportId.confirm.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const [pendingImport, setPendingImport] = useState<PendingImport | null>(null)

  const notifyFailure = (description?: string | null) =>
    toast.error(
      t(($) => $['newApp.appCreateFailed'], { ns: 'app' }),
      {
        description: description || undefined,
      },
    )

  const notifyRequestFailure = (error: unknown) => {
    if (!isDestinationMismatch(error)) {
      notifyFailure(getErrorMessage(error))
      return
    }
    notifyFailure(
      destination === 'roster'
        ? t(($) => $['newApp.importBelongsInStudio'], { ns: 'app' })
        : t(($) => $['newApp.importBelongsInAgents'], { ns: 'app' }),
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
    const redirectionTarget = await resolveImportedAppRedirectionTarget({
      id: app_id,
      mode: app_mode,
      permission_keys,
    })
    getRedirection(redirectionTarget, push, {
      currentUserId,
      resourceMaintainer: currentUserId,
      workspacePermissionKeys,
      isRbacEnabled: systemFeatures.rbac_enabled,
    })
  }

  const startImport = async (source: AppImportSource, callbacks: AppImportCallbacks = {}) => {
    if (importMutation.isPending) return

    let response: Import
    try {
      response = await importMutation.mutateAsync(source)
    } catch (error) {
      notifyRequestFailure(error)
      callbacks.onAbandoned?.()
      return
    }

    if (response.status === DSLImportStatus.PENDING) {
      setPendingImport({
        id: response.id,
        versions: {
          importedVersion: response.imported_dsl_version ?? '',
          systemVersion: response.current_dsl_version ?? '',
        },
        callbacks,
        open: true,
      })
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

  const closeVersionConfirm = () =>
    setPendingImport((current) => current && { ...current, open: false })

  const confirmPendingImport = async () => {
    if (!pendingImport?.open || confirmMutation.isPending) return

    let response: Import
    try {
      response = await confirmMutation.mutateAsync({ params: { import_id: pendingImport.id } })
    } catch (error) {
      notifyRequestFailure(error)
      return
    }

    if (response.status === DSLImportStatus.FAILED) {
      notifyFailure(response.error)
      return
    }
    closeVersionConfirm()
    await completeImport(response, pendingImport.callbacks)
  }

  return {
    startImport,
    isImporting: importMutation.isPending,
    /** Props for `DSLConfirmModal`, which every caller renders once beside its import entry. */
    versionConfirm: {
      open: pendingImport?.open ?? false,
      versions: pendingImport?.versions,
      confirmLoading: confirmMutation.isPending,
      onConfirm: confirmPendingImport,
      onCancel: () => {
        closeVersionConfirm()
        pendingImport?.callbacks.onAbandoned?.()
      },
    },
  }
}
