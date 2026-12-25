import type { ConsoleCallLogFile } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { LogFile } from './file-list-in-log'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useMutation } from '@tanstack/react-query'
import { capitalize } from 'es-toolkit/string'
import { useTranslation } from 'react-i18next'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
import { useObjectUrl } from '@/hooks/use-object-url'
import { TransferMethod } from '@/types/app'
import { downloadBlob } from '@/utils/download'
import { formatFileSize } from '@/utils/format'
import { getAgentCallFileLoader } from './agent-call-file-access'
import FileListInLog from './file-list-in-log'
import FileTypeIcon from './file-type-icon'
import { getFileAppearanceType, getFileExtension, getSupportFileType } from './utils'

function AgentCallFileActions({
  name,
  load,
  preview,
  compact,
}: {
  name: string
  load: () => Promise<Blob>
  preview: boolean
  compact: boolean
}) {
  const { t } = useTranslation(['common'])
  const request = useMutation({
    retry: false,
    gcTime: 0,
    mutationFn: async (action: 'download' | 'preview') => {
      const data = await load()
      if (action === 'preview') return data
      downloadBlob({ data, fileName: name })
      return undefined
    },
  })
  const previewUrl = useObjectUrl(request.data)
  const previewing = request.isPending && request.variables === 'preview'
  const downloading = request.isPending && request.variables === 'download'
  return (
    <>
      {preview && (
        <IconButton
          aria-label={`${t(($) => $['operation.view'])} ${name}`}
          aria-busy={previewing}
          disabled={request.isPending}
          focusableWhenDisabled={previewing}
          onClick={() => request.mutate('preview')}
        >
          {previewing ? <SpinnerIcon /> : <span aria-hidden className="i-ri-eye-line size-4" />}
        </IconButton>
      )}
      <IconButton
        aria-label={`${t(($) => $['operation.download'])} ${name}`}
        aria-busy={downloading}
        className={compact ? 'size-4' : undefined}
        disabled={request.isPending}
        focusableWhenDisabled={downloading}
        onClick={() => request.mutate('download')}
      >
        {downloading ? <SpinnerIcon /> : <span aria-hidden className="i-ri-download-line size-4" />}
      </IconButton>
      {previewUrl && (
        <Lightbox
          defaultOpen
          items={[{ value: previewUrl, src: previewUrl, name, size: request.data?.size }]}
          onOpenChangeComplete={(open) => {
            if (!open) request.reset()
          }}
        >
          <LightboxContent />
        </Lightbox>
      )}
    </>
  )
}

function variableLabel(file: ConsoleCallLogFile) {
  const { variable_name: name, variable_type: type } = file
  if (!name || !type) return null
  return (
    <span className="flex min-w-0 items-center gap-0.5 system-xs-regular text-text-tertiary">
      <span
        aria-hidden
        className="i-custom-vender-solid-development-variable-02 size-3.5 shrink-0 text-text-accent"
      />
      <span className="min-w-0 system-xs-medium wrap-anywhere text-text-accent">{name}</span>
      <span className="shrink-0">{type === 'file' ? capitalize(type) : type}</span>
    </span>
  )
}

export function AgentCallFiles({
  files,
  compact = false,
}: {
  files: ConsoleCallLogFile[]
  compact?: boolean
}) {
  const { t } = useTranslation(['agentV2'])
  const groups = new Map<string, { varName: string; label: ReactNode; list: LogFile[] }>()
  for (const [index, file] of files.entries()) {
    const key =
      file.variable_name && file.variable_type ? `${file.variable_type}:${file.variable_name}` : ''
    let group = groups.get(key)
    if (!group) {
      group = { varName: key, label: variableLabel(file), list: [] }
      groups.set(key, group)
    }
    const unavailableReason =
      file.availability === 'permission_denied'
        ? t(($) => $['subagentCalls.permissionDenied'])
        : file.availability === 'deleted'
          ? t(($) => $['subagentCalls.fileDeleted'])
          : undefined
    const load = getAgentCallFileLoader(file)
    const supportFileType = getSupportFileType(file.name, file.mime_type)
    group.list.push({
      // The same reference can occur in multiple output slots.
      id: `${file.reference}:${index}`,
      name: file.name,
      type: file.mime_type,
      size: file.size,
      progress: 100,
      transferMethod: TransferMethod.remote_url,
      supportFileType,
      appearanceType: getFileExtension(file.name, file.mime_type) === 'csv' ? 'excel' : undefined,
      unavailableReason,
      actions: load && (
        <AgentCallFileActions
          key={file.download_url}
          name={file.name}
          load={load}
          compact={compact}
          preview={!compact && supportFileType === 'image'}
        />
      ),
    })
  }

  const fileList = [...groups.values()]
  if (!compact) return <FileListInLog fileList={fileList} expandOnIconClick />

  return (
    <div className="flex flex-col gap-1">
      {fileList.map(({ varName, label, list }) => (
        <div key={varName} className="flex flex-col gap-1">
          {label}
          <ul className="flex flex-col gap-1">
            {list.map((file) => (
              <li
                key={file.id}
                className="flex min-h-7 items-center gap-1 rounded-lg bg-background-default px-2 py-1 system-xs-regular text-text-secondary shadow-xs"
              >
                <FileTypeIcon
                  type={file.appearanceType ?? getFileAppearanceType(file.name, file.type)}
                />
                <span className="min-w-0 flex-1 system-xs-medium wrap-break-word">{file.name}</span>
                {file.actions ?? (
                  <span className="text-text-tertiary">
                    {file.unavailableReason ?? formatFileSize(file.size)}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}
