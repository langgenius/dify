import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import * as React from 'react'

export function FileDropDisabledDemo() {
  const titleId = React.useId()
  const reasonId = React.useId()

  return (
    <FileDrop
      accept=".pdf,.md,.txt"
      multiple
      disabled
      onFilesSelect={() => {}}
      role="group"
      aria-labelledby={titleId}
      className="flex w-full max-w-md flex-col items-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center data-disabled:cursor-not-allowed data-disabled:border-divider-regular data-disabled:bg-background-section"
    >
      <span aria-hidden="true" className="i-ri-upload-cloud-2-line size-6 text-text-disabled" />
      <div className="flex flex-col gap-0.5">
        <p id={titleId} className="system-sm-medium text-text-secondary">
          Document limit reached for the Sandbox plan
        </p>
        <p id={reasonId} className="system-xs-regular text-text-tertiary">
          Upgrade to upload more documents.
        </p>
      </div>
      <FileDropTrigger render={<Button size="small" />} aria-describedby={reasonId}>
        Choose files
      </FileDropTrigger>
    </FileDrop>
  )
}
