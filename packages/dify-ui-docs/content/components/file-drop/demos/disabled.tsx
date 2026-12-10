import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'

export function FileDropDisabledDemo() {
  return (
    <FileDrop
      accept=".pdf,.md,.txt"
      multiple
      disabled
      onFilesSelect={() => {}}
      render={<section aria-label="Sandbox document upload" />}
      className="flex w-full max-w-md flex-col items-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center data-disabled:cursor-not-allowed data-disabled:border-divider-regular data-disabled:bg-background-section"
    >
      <span aria-hidden="true" className="i-ri-upload-cloud-2-line size-6 text-text-disabled" />
      <div className="flex flex-col gap-0.5">
        <p className="system-sm-medium text-text-secondary">
          Document limit reached for the Sandbox plan
        </p>
        <p className="system-xs-regular text-text-tertiary">Upgrade to upload more documents.</p>
      </div>
      <FileDropTrigger render={<Button size="small" />}>Choose files</FileDropTrigger>
    </FileDrop>
  )
}
