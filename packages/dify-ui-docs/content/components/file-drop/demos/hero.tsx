import type { FileDropRejection } from '@langgenius/dify-ui/file-drop'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'

type SelectedFile = {
  id: number
  file: File
}

const maxFiles = 5
const maxFileSize = 15 * 1024 * 1024

const sizeFormat = new Intl.NumberFormat('en', {
  notation: 'compact',
  style: 'unit',
  unit: 'byte',
  unitDisplay: 'narrow',
})

const rejectionLabels: Record<FileDropRejection['reason'], string> = {
  type: 'unsupported type',
  count: `over the ${maxFiles}-file limit`,
}

export function FileDropHeroDemo() {
  const [files, setFiles] = React.useState<SelectedFile[]>([])
  const [skipped, setSkipped] = React.useState<{ event: Event; messages: string[] }>()
  const nextIdRef = React.useRef(0)
  const hintId = React.useId()
  const errorId = React.useId()
  const hasSkipped = Boolean(skipped && skipped.messages.length > 0)
  const describedBy = hasSkipped ? `${hintId} ${errorId}` : hintId

  const reportSkipped = (event: Event, messages: string[]) =>
    setSkipped((current) =>
      current?.event === event
        ? { event, messages: [...current.messages, ...messages] }
        : { event, messages },
    )

  return (
    <div className="flex w-full max-w-md flex-col gap-3">
      <FileDrop
        accept=".pdf,.md,.txt,.docx"
        multiple
        maxFiles={maxFiles - files.length}
        onFilesSelect={(accepted, { event }) => {
          const valid = accepted
            .filter((file) => file.size <= maxFileSize)
            .map((file) => ({ id: ++nextIdRef.current, file }))
          setFiles((current) => [...current, ...valid])
          reportSkipped(
            event,
            accepted
              .filter((file) => file.size > maxFileSize)
              .map((file) => `${file.name} (over 15 MB)`),
          )
        }}
        onFilesReject={(rejections, { event }) =>
          reportSkipped(
            event,
            rejections.map(({ file, reason }) => `${file.name} (${rejectionLabels[reason]})`),
          )
        }
        render={<section aria-label="Knowledge base upload" />}
        className="flex flex-col items-center gap-1 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center transition-colors data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <span aria-hidden="true" className="i-ri-upload-cloud-2-line size-6 text-text-tertiary" />
        <p className="system-sm-regular text-text-secondary">
          Drag documents here, or{' '}
          <FileDropTrigger
            aria-describedby={describedBy}
            className="rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
          >
            browse
          </FileDropTrigger>
        </p>
        <p id={hintId} className="system-xs-regular text-text-tertiary">
          PDF, Markdown, TXT or DOCX. Up to 5 files, 15 MB each.
        </p>
      </FileDrop>
      {hasSkipped && skipped && (
        <p id={errorId} role="alert" className="system-xs-regular text-text-destructive">
          Skipped {skipped.messages.join(', ')}
        </p>
      )}
      {files.length > 0 && (
        <ul aria-label="Selected documents" className="flex flex-col gap-1">
          {files.map(({ id, file }) => (
            <li
              key={id}
              className="flex items-center gap-2 rounded-lg border border-components-panel-border bg-components-panel-bg py-1 ps-3 pe-1"
            >
              <span
                aria-hidden="true"
                className="i-ri-file-text-line size-4 shrink-0 text-text-tertiary"
              />
              <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
                {file.name}
              </span>
              <span className="shrink-0 system-xs-regular text-text-tertiary tabular-nums">
                {sizeFormat.format(file.size)}
              </span>
              <IconButton
                aria-label={`Remove ${file.name}`}
                size="md"
                className="active:bg-state-base-active"
                onClick={() => {
                  setFiles((current) => current.filter((item) => item.id !== id))
                  setSkipped(undefined)
                }}
              >
                <span aria-hidden="true" className="i-ri-close-line size-4" />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
