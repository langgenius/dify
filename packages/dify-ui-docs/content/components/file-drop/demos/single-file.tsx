import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import * as React from 'react'

export function FileDropSingleFileDemo() {
  const [file, setFile] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const errorId = React.useId()
  const describedBy = error ? errorId : undefined

  return (
    <div className="flex w-full max-w-md flex-col gap-2">
      <FileDrop
        accept=".csv"
        onFileSelect={(selected) => {
          setFile(selected)
          setError(null)
        }}
        onFilesReject={(rejections) => {
          setError(
            rejections.some(({ reason }) => reason === 'count')
              ? 'Drop one CSV file at a time.'
              : 'Annotations import only accepts .csv files.',
          )
        }}
        role="group"
        aria-label="Annotation CSV upload"
        className="flex min-h-20 items-center gap-3 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-4 transition-colors data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <span
          aria-hidden="true"
          className="i-ri-file-excel-2-line size-6 shrink-0 text-text-tertiary"
        />
        {file ? (
          <React.Fragment>
            <span className="min-w-0 flex-1 truncate system-sm-medium text-text-secondary">
              {file.name}
            </span>
            <FileDropTrigger
              aria-describedby={describedBy}
              render={<Button size="sm" className="shrink-0" />}
            >
              Replace file
            </FileDropTrigger>
          </React.Fragment>
        ) : (
          <p className="flex-1 system-sm-regular text-text-tertiary">
            Drag a CSV of question and answer pairs here, or{' '}
            <FileDropTrigger
              aria-describedby={describedBy}
              className="rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
            >
              browse
            </FileDropTrigger>
          </p>
        )}
      </FileDrop>
      {error && (
        <p id={errorId} role="alert" className="system-xs-regular text-text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
