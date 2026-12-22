'use client'

import type { AgentConfigFileItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { UseMutationResult } from '@tanstack/react-query'
import type { AgentConfigApiContext } from '../config-context'
import type { AgentFileNode } from '@/features/agent-v2/agent-composer/form-state'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { FileTreeIcon } from '@langgenius/dify-ui/file-tree'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { ORPCError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid } from 'uuid'
import { getFileSizeLimit } from '@/app/components/base/file-uploader/hooks'
import { getSupportFileType } from '@/app/components/base/file-uploader/utils'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import { consoleClient, consoleQuery } from '@/service/console'
import { getFileIconType } from '@/utils/file-icon'
import { formatFileSize } from '@/utils/format'

type PendingAgentFile = {
  id: string
  file: File
}

type AgentFilesUploadResult = {
  files: AgentConfigFileItemResponse[]
  failures: { id: string; message?: string }[]
}

type AgentFilesUploadMutation = UseMutationResult<AgentFilesUploadResult, Error, PendingAgentFile[]>

function toAgentFileNode(committedFile: AgentConfigFileItemResponse): AgentFileNode {
  return {
    id: committedFile.name,
    name: committedFile.name,
    icon: getFileIconType(committedFile.name, committedFile.mime_type),
    fileId: committedFile.file_id ?? undefined,
    configName: committedFile.name,
    size: committedFile.size ?? undefined,
    hash: committedFile.hash ?? undefined,
    mimeType: committedFile.mime_type ?? undefined,
  }
}

function getServerMessage(error: unknown) {
  return error instanceof ORPCError ? error.message : undefined
}

function AgentFileDropzone({
  describedBy,
  disabled,
  onAdd,
}: {
  describedBy?: string
  disabled: boolean
  onAdd: (files: File[]) => void
}) {
  const { t } = useTranslation(['agentV2'])

  return (
    <FileDrop
      multiple
      disabled={disabled}
      onFilesSelect={onAdd}
      role="group"
      aria-label={t(($) => $['agentDetail.configure.files.upload.title'])}
      className="flex h-16 items-center rounded-[10px] border border-dashed border-components-dropzone-border bg-components-dropzone-bg text-sm font-normal data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
    >
      <div className="flex w-full items-center justify-center space-x-2">
        <span aria-hidden className="i-ri-upload-cloud-2-line size-6 text-text-tertiary" />
        <div className="text-text-tertiary">
          {t(($) => $['agentDetail.configure.files.upload.dropzone'])}
          <FileDropTrigger
            aria-describedby={describedBy}
            className="ms-1 rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
          >
            {t(($) => $['agentDetail.configure.files.upload.browse'])}
          </FileDropTrigger>
        </div>
      </div>
    </FileDrop>
  )
}

function AgentFileUploadPanel({ uploadFiles }: { uploadFiles: AgentFilesUploadMutation }) {
  const { t } = useTranslation(['agentV2'])
  const { t: tAppDebug } = useTranslation(['appDebug'])
  const { t: tCommon } = useTranslation(['common'])
  const limitTipId = useId()
  const { data: fileUploadConfig } = useQuery(consoleQuery.files.upload.get.queryOptions())
  const { imgSizeLimit, docSizeLimit, audioSizeLimit, videoSizeLimit } =
    getFileSizeLimit(fileUploadConfig)
  const [pendingFiles, setPendingFiles] = useState<PendingAgentFile[]>([])
  const isUploading = uploadFiles.isPending
  const failures = uploadFiles.isError
    ? uploadFiles.variables.map(({ id }) => ({ id, message: getServerMessage(uploadFiles.error) }))
    : (uploadFiles.data?.failures ?? [])

  const getSizeLimit = (file: File) => {
    const fileType = getSupportFileType(file.name, file.type)

    switch (fileType) {
      case SupportUploadFileTypes.image:
        return { fileType, sizeLimit: imgSizeLimit }
      case SupportUploadFileTypes.audio:
        return { fileType, sizeLimit: audioSizeLimit }
      case SupportUploadFileTypes.video:
        return { fileType, sizeLimit: videoSizeLimit }
      default:
        return {
          fileType: SupportUploadFileTypes.document,
          sizeLimit: docSizeLimit,
        }
    }
  }

  const getSizeError = (file: File) => {
    const { fileType, sizeLimit } = getSizeLimit(file)
    if (file.size <= sizeLimit) return

    return tCommon(($) => $['fileUploader.uploadFromComputerLimit'], {
      type: fileType,
      size: formatFileSize(sizeLimit),
    })
  }

  const handleAdd = (files: File[]) => {
    setPendingFiles((current) => [...current, ...files.map((file) => ({ id: uuid(), file }))])
  }

  const handleUpload = () => {
    uploadFiles.mutate(pendingFiles, {
      onSuccess: (result) => {
        if (result.failures.length === 0) return
        setPendingFiles((current) =>
          current.filter(({ id }) => result.failures.some((failure) => failure.id === id)),
        )
      },
    })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['agentDetail.configure.files.upload.title'])}</DialogTitle>
        <DialogDescription>
          {t(($) => $['agentDetail.configure.files.upload.description'])}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={tCommon(($) => $['operation.close'])} />
      </DialogHeader>
      <DialogBody>
        <AgentFileDropzone describedBy={limitTipId} disabled={isUploading} onAdd={handleAdd} />
        {pendingFiles.length > 0 && (
          <ul className="mt-2 space-y-2">
            {pendingFiles.map(({ id, file }) => {
              const failure = failures.find((item) => item.id === id)
              const error =
                getSizeError(file) ??
                (failure &&
                  (failure.message ?? t(($) => $['agentDetail.configure.files.upload.failed'])))

              return (
                <li
                  key={id}
                  className="flex items-center rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs hover:bg-components-panel-on-panel-item-bg-hover"
                >
                  <div className="flex items-center justify-center p-3">
                    <FileTreeIcon type={getFileIconType(file.name, file.type)} />
                  </div>
                  <div className="flex min-w-0 grow flex-col items-start gap-0.5 py-1 pe-2">
                    <span className="max-w-full min-w-0 truncate text-[12px] leading-4 font-medium text-text-secondary">
                      {file.name}
                    </span>
                    <div className="flex h-3 items-center gap-1 self-stretch text-2xs leading-3 font-medium text-text-tertiary uppercase">
                      <span>{t(($) => $['agentDetail.configure.files.upload.fileType'])}</span>
                      <span aria-hidden="true" className="text-text-quaternary">
                        ·
                      </span>
                      <span>{formatFileSize(file.size)}</span>
                    </div>
                    {error && (
                      <p role="alert" className="system-xs-regular text-text-destructive">
                        {error}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center pe-3">
                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <IconButton
                            aria-label={t(($) => $['agentDetail.configure.files.remove'], {
                              name: file.name,
                            })}
                            disabled={isUploading}
                            onClick={() =>
                              setPendingFiles((current) => current.filter((item) => item.id !== id))
                            }
                          >
                            <span aria-hidden className="i-ri-delete-bin-line size-4" />
                          </IconButton>
                        }
                      />
                      <TooltipContent>{tCommon(($) => $['operation.remove'])}</TooltipContent>
                    </Tooltip>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
        <p id={limitTipId} className="mt-2 system-xs-regular text-text-tertiary">
          {tAppDebug(($) => $['variableConfig.maxNumberTip'], {
            docLimit: formatFileSize(docSizeLimit),
            imgLimit: formatFileSize(imgSizeLimit),
            audioLimit: formatFileSize(audioSizeLimit),
            videoLimit: formatFileSize(videoSizeLimit),
          })}
        </p>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button disabled={isUploading} />}>
          {tCommon(($) => $['operation.cancel'])}
        </DialogClose>
        <Button
          type="button"
          variant="primary"
          disabled={
            pendingFiles.length === 0 || pendingFiles.some(({ file }) => getSizeError(file))
          }
          loading={isUploading}
          onClick={handleUpload}
        >
          {t(($) => $['agentDetail.configure.files.upload.action'])}
        </Button>
      </DialogFooter>
    </>
  )
}

export function AgentFileUploadDialog({
  apiContext,
  handle,
  open,
  onOpenChange,
  onUploaded,
}: Pick<DialogProps, 'handle' | 'open' | 'onOpenChange'> & {
  apiContext: AgentConfigApiContext
  onUploaded: (files: AgentFileNode[]) => void
}) {
  const actionsRef = useRef<DialogActions>(null)
  const uploadFiles = useMutation({
    meta: { errorToast: false },
    mutationFn: async (pendingFiles: PendingAgentFile[]): Promise<AgentFilesUploadResult> => {
      const uploads = await Promise.allSettled(
        pendingFiles.map(({ file }) => consoleClient.files.upload.post({ body: { file } })),
      )
      const failures = pendingFiles.flatMap(({ id }, index) => {
        const upload = uploads[index]
        return upload?.status === 'rejected'
          ? [{ id, message: getServerMessage(upload.reason) }]
          : []
      })
      const upload_file_ids = uploads.flatMap((upload) =>
        upload.status === 'fulfilled' ? [upload.value.id] : [],
      )
      if (upload_file_ids.length === 0) return { files: [], failures }

      const body = { upload_file_ids }
      const { files } = apiContext.workflow
        ? await consoleClient.apps.byAppId.agent.config.files.batch.post({
            params: { app_id: apiContext.workflow.appId },
            query: {
              node_id: apiContext.workflow.nodeId,
              draft_type: apiContext.draftType,
              version_id: apiContext.versionId,
            },
            body,
          })
        : await consoleClient.agent.byAgentId.config.files.batch.post({
            params: { agent_id: apiContext.agentId },
            query: {
              draft_type: apiContext.draftType,
              version_id: apiContext.versionId,
            },
            body,
          })
      return { files, failures }
    },
    onSuccess: ({ files, failures }) => {
      if (files.length > 0) onUploaded(files.map(toAgentFileNode))
      if (failures.length === 0) actionsRef.current?.close()
    },
  })

  return (
    <Dialog
      handle={handle}
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && uploadFiles.isPending) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) uploadFiles.reset()
      }}
      disablePointerDismissal
    >
      <DialogContent backdropProps={{ forceRender: true }}>
        <AgentFileUploadPanel uploadFiles={uploadFiles} />
      </DialogContent>
    </Dialog>
  )
}
