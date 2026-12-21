'use client'

import type { PostAgentByAgentIdConfigSkillsUploadResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { PostAppsByAppIdAgentConfigSkillsUploadResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { AgentConfigApiContext } from '../config-context'
import type { AgentSkill } from '@/features/agent-v2/agent-composer/form-state'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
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
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { getFileSizeLimit } from '@/app/components/base/file-uploader/hooks'
import { toast } from '@/app/notifications'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { formatFileSize } from '@/utils/format'

const getSkillNameFromFile = (file: File) =>
  file.name.replace(/\.(?:skill|zip)$/iu, '') || file.name

const toUploadedSkill = (
  response:
    | PostAgentByAgentIdConfigSkillsUploadResponse
    | PostAppsByAppIdAgentConfigSkillsUploadResponse,
  file: File,
): AgentSkill => {
  const name = response.skill?.name ?? getSkillNameFromFile(file)

  return {
    description: response.skill?.description ?? undefined,
    fileId: response.skill?.file_id ?? undefined,
    hash: response.skill?.hash ?? undefined,
    id: name,
    mimeType: response.skill?.mime_type ?? undefined,
    name,
    size: response.skill?.size ?? undefined,
  }
}

function AgentSkillPackageUploader({
  disabled,
  file,
  onChange,
  showWarning,
}: {
  disabled: boolean
  file?: File
  onChange: (file?: File) => void
  showWarning: boolean
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const sizeLimitId = useId()
  const { data: fileUploadConfig } = useQuery(consoleQuery.files.upload.get.queryOptions())
  const { skillSizeLimit } = getFileSizeLimit(fileUploadConfig)

  const selectFile = (uploadFile: File) => {
    if (uploadFile.size > skillSizeLimit) {
      toast.error(
        t(($) => $['agentDetail.configure.skills.upload.sizeLimit'], {
          sizeLimit: formatFileSize(skillSizeLimit),
        }),
      )
      return
    }

    onChange(uploadFile)
  }

  return (
    <FileDrop
      accept=".zip,.skill"
      disabled={disabled}
      onFileSelect={selectFile}
      onFilesReject={() =>
        toast.error(t(($) => $['agentDetail.configure.skills.upload.invalidFile']))
      }
      role="group"
      aria-label={t(($) => $['agentDetail.configure.skills.upload.title'])}
      className="group"
    >
      {!file && (
        <div className="flex h-16 items-center rounded-[10px] border border-dashed border-components-dropzone-border bg-components-dropzone-bg text-sm font-normal group-data-dragging:border-components-dropzone-border-accent group-data-dragging:bg-components-dropzone-bg-accent">
          <div className="flex w-full items-center justify-center space-x-2">
            <span aria-hidden className="i-ri-upload-cloud-2-line size-6 text-text-tertiary" />
            <div className="text-text-tertiary">
              {t(($) => $['agentDetail.configure.skills.upload.dropzone'])}
              <FileDropTrigger
                aria-describedby={sizeLimitId}
                className="ms-1 rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
              >
                {t(($) => $['agentDetail.configure.skills.upload.browse'])}
              </FileDropTrigger>
            </div>
          </div>
        </div>
      )}
      {file && (
        <div className="flex items-center rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs hover:bg-components-panel-on-panel-item-bg-hover">
          <div className="flex items-center justify-center p-3">
            <span aria-hidden className="i-ri-file-zip-line size-6 shrink-0 text-text-tertiary" />
          </div>
          <div className="flex min-w-0 grow flex-col items-start gap-0.5 py-1 pe-2">
            <span className="max-w-full min-w-0 truncate text-[12px] leading-4 font-medium text-text-secondary">
              {file.name}
            </span>
            <div className="flex h-3 items-center gap-1 self-stretch text-2xs leading-3 font-medium text-text-tertiary uppercase">
              <span>{t(($) => $['agentDetail.configure.skills.upload.fileType'])}</span>
              <span aria-hidden="true" className="text-text-quaternary">
                ·
              </span>
              <span>{formatFileSize(file.size)}</span>
            </div>
          </div>
          <div className="flex items-center pe-3">
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={tCommon(($) => $['operation.remove'])}
                    disabled={disabled}
                    onClick={() => onChange(undefined)}
                  >
                    <span aria-hidden className="i-ri-delete-bin-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>{tCommon(($) => $['operation.remove'])}</TooltipContent>
            </Tooltip>
          </div>
        </div>
      )}
      <p id={sizeLimitId} className="mt-2 system-xs-regular text-text-tertiary">
        {t(($) => $['agentDetail.configure.skills.upload.sizeLimit'], {
          sizeLimit: formatFileSize(skillSizeLimit),
        })}
      </p>
      {showWarning && (
        <Alert type="warning" className="mt-2">
          <AlertTitle>
            <ul className="list-disc space-y-1 ps-4">
              <li>
                <Trans
                  i18nKey={($) => $['agentDetail.configure.skills.upload.warning.specification']}
                  ns="agentV2"
                  components={{
                    specificationLink: (
                      <Link
                        href="https://agentskills.io/specification"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rounded-sm underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      />
                    ),
                  }}
                />
              </li>
              <li>{t(($) => $['agentDetail.configure.skills.upload.warning.files'])}</li>
            </ul>
          </AlertTitle>
        </Alert>
      )}
    </FileDrop>
  )
}

function AgentSkillUploadPanel({
  isError,
  isPending,
  onUpload,
}: {
  isError: boolean
  isPending: boolean
  onUpload: (file: File) => void
}) {
  const { t } = useTranslation(['agentV2', 'common'])
  const { t: tCommon } = useTranslation(['common'])
  const [file, setFile] = useState<File>()

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['agentDetail.configure.skills.upload.title'])}</DialogTitle>
        <DialogDescription>
          {t(($) => $['agentDetail.configure.skills.upload.description'])}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        <AgentSkillPackageUploader
          disabled={isPending}
          file={file}
          onChange={setFile}
          showWarning={isError}
        />
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button disabled={isPending} />}>
          {tCommon(($) => $['operation.cancel'])}
        </DialogClose>
        <Button
          type="button"
          variant="primary"
          disabled={!file}
          loading={isPending}
          onClick={() => {
            if (file) onUpload(file)
          }}
        >
          {t(($) => $['agentDetail.configure.skills.upload.action'])}
        </Button>
      </DialogFooter>
    </>
  )
}

export function AgentSkillUploadDialog({
  apiContext,
  handle,
  onUploaded,
  open,
  onOpenChange,
}: Pick<DialogProps, 'handle' | 'open' | 'onOpenChange'> & {
  apiContext: AgentConfigApiContext
  onUploaded?: (skill: AgentSkill) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const actionsRef = useRef<DialogActions>(null)
  const uploadAgentSkillMutation = useMutation(
    consoleQuery.agent.byAgentId.config.skills.upload.post.mutationOptions(),
  )
  const uploadWorkflowSkillMutation = useMutation(
    consoleQuery.apps.byAppId.agent.config.skills.upload.post.mutationOptions(),
  )
  const uploadSkillMutation = apiContext.workflow
    ? uploadWorkflowSkillMutation
    : uploadAgentSkillMutation

  const handleUpload = (file: File) => {
    if (uploadSkillMutation.isPending) return

    const options = {
      onSuccess: (
        response:
          | PostAgentByAgentIdConfigSkillsUploadResponse
          | PostAppsByAppIdAgentConfigSkillsUploadResponse,
      ) => {
        toast.success(t(($) => $['agentDetail.configure.skills.upload.success']))
        onUploaded?.(toUploadedSkill(response, file))
        actionsRef.current?.close()
      },
    }

    if (apiContext.workflow) {
      uploadWorkflowSkillMutation.mutate(
        {
          params: {
            app_id: apiContext.workflow.appId,
          },
          query: {
            node_id: apiContext.workflow.nodeId,
            draft_type: apiContext.draftType,
            version_id: apiContext.versionId,
          },
          body: {
            file,
          },
        },
        options,
      )
      return
    }

    uploadAgentSkillMutation.mutate(
      {
        params: {
          agent_id: apiContext.agentId,
        },
        query: {
          draft_type: apiContext.draftType,
          version_id: apiContext.versionId,
        },
        body: {
          file,
        },
      },
      options,
    )
  }

  return (
    <Dialog
      handle={handle}
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && uploadSkillMutation.isPending) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) uploadSkillMutation.reset()
      }}
      disablePointerDismissal
    >
      <DialogContent backdropProps={{ forceRender: true }}>
        <AgentSkillUploadPanel
          isError={uploadSkillMutation.isError}
          isPending={uploadSkillMutation.isPending}
          onUpload={handleUpload}
        />
      </DialogContent>
    </Dialog>
  )
}
