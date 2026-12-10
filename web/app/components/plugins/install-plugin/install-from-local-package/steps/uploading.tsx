'use client'
import type { Dependency, Plugin, PluginDeclaration } from '../../../types'
import { Button } from '@langgenius/dify-ui/button'
import { ORPCError } from '@orpc/client'
import { memo, useCallback, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleClient } from '@/service/console'
import Card from '../../../card'

const i18nPrefix = 'installModal'

type PackageUploadResponse = {
  unique_identifier: string
  manifest: PluginDeclaration
}

// Packages can be large: the upload transport keeps the legacy XHR behavior of no client timeout.
const uploadOptions = { context: { onUploadProgress: () => {} } }

function uploadPluginFile(file: File, isBundle: boolean): Promise<unknown> {
  const upload = consoleClient.workspaces.current.plugin.upload
  return isBundle
    ? upload.bundle.post({ body: { bundle: file } }, uploadOptions)
    : upload.pkg.post({ body: { pkg: file } }, uploadOptions)
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isPackageUploadResponse(value: unknown): value is PackageUploadResponse {
  if (!isObject(value)) return false

  return typeof value.unique_identifier === 'string' && isObject(value.manifest)
}

type Props = {
  isBundle: boolean
  file: File
  onCancel: () => void
  onPackageUploaded: (result: { uniqueIdentifier: string; manifest: PluginDeclaration }) => void
  onBundleUploaded: (result: Dependency[]) => void
  onFailed: (errorMsg: string) => void
}

const Uploading = ({
  isBundle,
  file,
  onCancel,
  onPackageUploaded,
  onBundleUploaded,
  onFailed,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin'])
  const fileName = file.name
  const handleUploadedResponse = useCallback(
    (response: unknown) => {
      if (isBundle) {
        if (Array.isArray(response)) {
          onBundleUploaded(response)
          return
        }
        onFailed(t(($) => $[`${i18nPrefix}.uploadFailed`], { ns: 'plugin' }))
        return
      }

      if (!isPackageUploadResponse(response)) {
        onFailed(t(($) => $[`${i18nPrefix}.uploadFailed`], { ns: 'plugin' }))
        return
      }

      onPackageUploaded({
        uniqueIdentifier: response.unique_identifier,
        manifest: response.manifest,
      })
    },
    [isBundle, onBundleUploaded, onFailed, onPackageUploaded, t],
  )

  const handleUpload = useCallback(async () => {
    try {
      handleUploadedResponse(await uploadPluginFile(file, isBundle))
    } catch (error: unknown) {
      // Only server answers carry a user-facing message; transport errors use the localized fallback.
      const message = error instanceof ORPCError ? error.message : undefined
      if (message) {
        onFailed(message)
        return
      }
      onFailed(t(($) => $[`${i18nPrefix}.uploadFailed`], { ns: 'plugin' }))
    }
  }, [file, handleUploadedResponse, isBundle, onFailed, t])

  useEffect(() => {
    void handleUpload()
  }, [handleUpload])
  return (
    <>
      <div className="flex flex-col items-start justify-center gap-2 self-stretch px-6 py-3">
        <div className="flex items-center gap-1 self-stretch">
          <span className="i-ri-loader-2-line size-4 animate-spin-slow text-text-accent" />
          <div className="system-md-regular text-text-secondary">
            {t(($) => $[`${i18nPrefix}.uploadingPackage`], {
              ns: 'plugin',
              packageName: fileName,
            })}
          </div>
        </div>
        <div className="flex flex-wrap content-start items-start gap-1 self-stretch rounded-2xl bg-background-section-burn p-2">
          <Card
            className="w-full"
            payload={{ name: fileName } as Plugin}
            isLoading
            loadingFileName={fileName}
            installed={false}
          />
        </div>
      </div>

      {/* Action Buttons */}
      <div className="flex items-center justify-end gap-2 self-stretch p-6 pt-5">
        <Button variant="secondary" className="min-w-18" onClick={onCancel}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button variant="primary" className="min-w-18" disabled>
          {t(($) => $[`${i18nPrefix}.install`], { ns: 'plugin' })}
        </Button>
      </div>
    </>
  )
}

export default memo(Uploading)
