import type { ConsoleCallLogFile } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { LogFile } from './file-list-in-log'
import { capitalize } from 'es-toolkit/string'
import { useTranslation } from 'react-i18next'
import { API_PREFIX } from '@/config'
import { TransferMethod } from '@/types/app'
import { formatFileSize } from '@/utils/format'
import FileListInLog from './file-list-in-log'
import FileTypeIcon from './file-type-icon'
import { getFileAppearanceType, getFileExtension, getSupportFileType } from './utils'

function downloadUrl(file: ConsoleCallLogFile) {
  if (file.availability !== 'available' || !file.download_url) return undefined
  return URL.canParse(API_PREFIX) ? new URL(file.download_url, API_PREFIX).href : file.download_url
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
  const { t } = useTranslation(['agentV2', 'common'])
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
    group.list.push({
      // The same reference can occur in multiple output slots.
      id: `${file.reference}:${index}`,
      name: file.name,
      type: file.mime_type,
      size: file.size,
      progress: 100,
      transferMethod: TransferMethod.remote_url,
      supportFileType: getSupportFileType(file.name, file.mime_type),
      appearanceType: getFileExtension(file.name, file.mime_type) === 'csv' ? 'excel' : undefined,
      unavailableReason,
      url: downloadUrl(file),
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
                {file.url ? (
                  <a
                    href={file.url}
                    download={file.name}
                    aria-label={`${t(($) => $['operation.download'], { ns: 'common' })} ${file.name}`}
                    className="flex size-4 shrink-0 items-center justify-center rounded-sm text-text-tertiary outline-state-accent-solid hover:text-text-primary focus-visible:outline-2 focus-visible:outline-solid"
                  >
                    <span aria-hidden className="i-ri-download-line size-3.5" />
                  </a>
                ) : (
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
