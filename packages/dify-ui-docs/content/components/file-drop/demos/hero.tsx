import type { FileDropRejection } from '@langgenius/dify-ui/file-drop'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'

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
  const [files, setFiles] = React.useState<File[]>([])
  const [skipped, setSkipped] = React.useState<{ event: Event; messages: string[] }>()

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
          setFiles((current) => [
            ...current,
            ...accepted.filter((file) => file.size <= maxFileSize),
          ])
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
          <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent hover:underline">
            browse
          </FileDropTrigger>
        </p>
        <p className="system-xs-regular text-text-tertiary">
          PDF, Markdown, TXT or DOCX. Up to 5 files, 15 MB each.
        </p>
      </FileDrop>
      {skipped && skipped.messages.length > 0 && (
        <p role="alert" className="system-xs-regular text-text-destructive">
          Skipped {skipped.messages.join(', ')}
        </p>
      )}
      {files.length > 0 && (
        <ul aria-label="Selected documents" className="flex flex-col gap-1">
          {files.map((file, index) => (
            <li
              key={`${file.name}-${file.lastModified}-${index}`}
              className="flex items-center gap-2 rounded-lg border border-components-panel-border bg-components-panel-bg py-1 ps-3 pe-1"
            >
              <span
                aria-hidden="true"
                className="i-ri-file-text-line size-4 shrink-0 text-text-tertiary"
              />
              <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
                {file.name}
              </span>
              <span className="shrink-0 system-xs-regular text-text-tertiary">
                {sizeFormat.format(file.size)}
              </span>
              <IconButton
                aria-label={`Remove ${file.name}`}
                size="md"
                onClick={() => setFiles((current) => current.filter((item) => item !== file))}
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
