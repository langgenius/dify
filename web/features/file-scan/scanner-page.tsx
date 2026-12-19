'use client'

import type { FileScanProviderResponse } from '@dify/contracts/api/console/file-scan/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useIsMutating, useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { ProviderTypeIcon } from './provider-type-icon'
import { isFileScanProviderType, useFileScanProviderTypeLabel } from './provider-types'
import { FileScanProviderDialogContent } from './scanner-dialog'

function DeleteScannerConfirm({
  onDeleted,
  provider,
}: {
  onDeleted: () => void
  provider: FileScanProviderResponse
}) {
  const { t } = useTranslation(['fileScan'])
  const { t: tCommon } = useTranslation(['common'])
  const deleteMutation = useMutation(
    consoleQuery.fileScan.providers.byProviderId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['scanner.deleteTitle'], { name: provider.name })}
        </AlertDialogTitle>
        <AlertDialogDescription>{t(($) => $['scanner.deleteDescription'])}</AlertDialogDescription>
        {deleteMutation.isError && (
          <p
            role="alert"
            className="rounded-lg bg-state-destructive-hover px-3 py-2 system-xs-regular text-text-destructive"
          >
            {getErrorMessage(deleteMutation.error) ?? t(($) => $['scanner.deleteFailed'])}
          </p>
        )}
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={deleteMutation.isPending}>
          {tCommon(($) => $['operation.cancel'])}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          loading={deleteMutation.isPending}
          onClick={() => {
            if (deleteMutation.isPending) return
            deleteMutation.mutate(
              { params: { provider_id: provider.id } },
              { onSuccess: onDeleted },
            )
          }}
        >
          {tCommon(($) => $['operation.delete'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

function ScannerItem({
  canManage,
  deleteDialogHandle,
  provider,
  scannerDialogHandle,
}: {
  canManage: boolean
  deleteDialogHandle: AlertDialogHandle<FileScanProviderResponse>
  provider: FileScanProviderResponse
  scannerDialogHandle: DialogHandle<FileScanProviderResponse | undefined>
}) {
  const { t } = useTranslation(['fileScan'])
  const { t: tCommon } = useTranslation(['common'])
  const typeLabel = useFileScanProviderTypeLabel()
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const nameId = useId()
  const statusId = useId()
  const testLabelId = useId()
  const editLabelId = useId()
  const deleteLabelId = useId()
  const testMutation = useMutation(
    consoleQuery.fileScan.providers.byProviderId.test.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const hasError = provider.status === 'error'

  return (
    <li className="rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg px-4 py-3 shadow-xs">
      <div className="flex items-center gap-3">
        {isFileScanProviderType(provider.provider_type) && (
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-divider-regular bg-background-default-dodge">
            <ProviderTypeIcon type={provider.provider_type} />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span id={nameId} className="truncate system-sm-semibold text-text-primary">
              {provider.name}
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              <StatusDot status={hasError ? 'error' : 'success'} />
              <span
                id={statusId}
                className={
                  hasError
                    ? 'system-xs-medium text-text-destructive'
                    : 'system-xs-medium text-text-success'
                }
              >
                {t(($) => (hasError ? $['scanner.status.error'] : $['scanner.status.active']))}
              </span>
              {hasError && provider.last_error && (
                <Infotip>
                  <InfotipTrigger aria-labelledby={`${statusId} ${nameId}`} />
                  <InfotipContent aria-labelledby={statusId} className="max-w-80">
                    {provider.last_error}
                  </InfotipContent>
                </Infotip>
              )}
            </span>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 system-xs-regular text-text-tertiary">
            <span>{typeLabel(provider.provider_type)}</span>
            <span aria-hidden>·</span>
            <span>{t(($) => $['scanner.usedBy'], { count: provider.policy_count })}</span>
            <span aria-hidden>·</span>
            <span>
              {provider.last_tested_at
                ? t(($) => $['scanner.lastTested'], {
                    time: formatTimeFromNow(provider.last_tested_at * 1000),
                  })
                : t(($) => $['scanner.neverTested'])}
            </span>
          </div>
        </div>
        {canManage && (
          <div className="flex shrink-0 items-center gap-1">
            <Button
              aria-labelledby={`${testLabelId} ${nameId}`}
              size="sm"
              loading={testMutation.isPending}
              onClick={() => testMutation.mutate({ params: { provider_id: provider.id } })}
            >
              <span id={testLabelId}>{t(($) => $['scanner.test'])}</span>
            </Button>
            <DialogTrigger
              handle={scannerDialogHandle}
              payload={provider}
              aria-labelledby={`${editLabelId} ${nameId}`}
              render={<Button size="sm" />}
            >
              <span id={editLabelId}>{tCommon(($) => $['operation.edit'])}</span>
            </DialogTrigger>
            <AlertDialogTrigger
              handle={deleteDialogHandle}
              payload={provider}
              aria-labelledby={`${deleteLabelId} ${nameId}`}
              render={<Button size="sm" />}
            >
              <span id={deleteLabelId}>{tCommon(($) => $['operation.delete'])}</span>
            </AlertDialogTrigger>
          </div>
        )}
      </div>
      {testMutation.isError && (
        <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
          {getErrorMessage(testMutation.error) ?? t(($) => $['scanner.testFailed'])}
        </p>
      )}
    </li>
  )
}

type FileScanProvidersPageProps = {
  /** The host page places the toolbar in its own header, as the other Integrations sections do. */
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

export function FileScanProvidersPage({ layout }: FileScanProvidersPageProps) {
  const { t } = useTranslation(['fileScan'])
  const { t: tCommon } = useTranslation(['common'])
  const { canManageCredential: canManage } = useCredentialPermissions()
  const providersQuery = useQuery(consoleQuery.fileScan.providers.get.queryOptions())
  const { data: providerTypes } = useQuery(
    consoleQuery.fileScan.providerTypes.get.queryOptions({ enabled: canManage }),
  )
  const [scannerDialogHandle] = useState(() =>
    createDialogHandle<FileScanProviderResponse | undefined>(),
  )
  const [deleteDialogHandle] = useState(() => createAlertDialogHandle<FileScanProviderResponse>())
  const addButtonRef = useRef<HTMLButtonElement>(null)
  const deletedScannerRef = useRef(false)
  const isSavingProvider =
    useIsMutating({
      mutationKey: consoleQuery.fileScan.providers.post.key({ type: 'mutation' }),
    }) +
      useIsMutating({
        mutationKey: consoleQuery.fileScan.providers.byProviderId.patch.key({ type: 'mutation' }),
      }) >
    0
  const isDeletingProvider =
    useIsMutating({
      mutationKey: consoleQuery.fileScan.providers.byProviderId.delete.key({ type: 'mutation' }),
    }) > 0
  const providers = providersQuery.data?.data ?? []

  // Only owners and admins get an action; everyone else sees the read-only notice in the body.
  const toolbar = canManage ? (
    <div className="flex w-full justify-end">
      <DialogTrigger
        handle={scannerDialogHandle}
        payload={undefined}
        render={<Button ref={addButtonRef} variant="secondary" disabled={!providerTypes} />}
      >
        <span aria-hidden className="i-ri-add-line size-4" />
        {t(($) => $['scanner.add'])}
      </DialogTrigger>
    </div>
  ) : null

  const body = (
    <div className="flex flex-col gap-3">
      {!canManage && (
        <p className="flex items-center gap-2 rounded-lg border border-components-panel-border bg-background-section px-3 py-2 system-xs-regular text-text-tertiary">
          <span aria-hidden className="i-ri-lock-2-line size-4 shrink-0" />
          {t(($) => $['scanner.readOnly'])}
        </p>
      )}

      {providersQuery.isPending && <LoadingPlaceholder className="py-10" />}
      {providersQuery.isError && (
        <div
          role="alert"
          className="flex items-center gap-3 rounded-xl border border-components-panel-border bg-background-section p-4"
        >
          <span aria-hidden className="i-ri-error-warning-line size-5 text-text-destructive" />
          <p className="min-w-0 flex-1 system-sm-regular text-text-secondary">
            {t(($) => $['scanner.loadFailed'])}
          </p>
          <Button onClick={() => void providersQuery.refetch()}>
            {tCommon(($) => $['operation.retry'])}
          </Button>
        </div>
      )}
      {providersQuery.isSuccess && !providers.length && (
        <p className="rounded-xl bg-background-section p-6 system-sm-regular text-text-tertiary">
          {t(($) => $['scanner.empty'])}
        </p>
      )}
      {providers.length > 0 && (
        <ul className="flex flex-col gap-2">
          {providers.map((provider) => (
            <ScannerItem
              key={provider.id}
              canManage={canManage}
              deleteDialogHandle={deleteDialogHandle}
              provider={provider}
              scannerDialogHandle={scannerDialogHandle}
            />
          ))}
        </ul>
      )}

      <Dialog
        handle={scannerDialogHandle}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (open && !providerTypes) {
            details.cancel()
            return
          }
          if (!open && isSavingProvider && details.reason !== 'imperative-action') {
            details.cancel()
          }
        }}
      >
        {({ payload: provider }) =>
          providerTypes && (
            <FileScanProviderDialogContent
              provider={provider}
              providerTypes={providerTypes.data}
              onSaved={() => scannerDialogHandle.close()}
            />
          )
        }
      </Dialog>

      <AlertDialog
        handle={deleteDialogHandle}
        onOpenChange={(open, details) => {
          if (open) {
            deletedScannerRef.current = false
          } else if (isDeletingProvider && details.reason !== 'imperative-action') {
            details.cancel()
          } else if (!details.trigger?.isConnected) {
            deletedScannerRef.current = true
          }
        }}
      >
        {({ payload: provider }) =>
          provider && (
            <AlertDialogContent
              backdropProps={{ forceRender: true }}
              finalFocus={() => (deletedScannerRef.current ? (addButtonRef.current ?? true) : true)}
            >
              <DeleteScannerConfirm
                provider={provider}
                onDeleted={() => {
                  deletedScannerRef.current = true
                  deleteDialogHandle.close()
                }}
              />
            </AlertDialogContent>
          )
        }
      </AlertDialog>
    </div>
  )

  return layout({ body, toolbar })
}
