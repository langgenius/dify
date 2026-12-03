import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'

export function FileDropDisabledDemo() {
  return (
    <FileDrop
      accept=".pdf,.md,.txt"
      multiple
      disabled
      onFilesSelect={() => {}}
      render={<section aria-label="Knowledge base upload" />}
      className="flex w-full max-w-md flex-col items-center gap-1 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center data-disabled:opacity-60"
    >
      <p className="system-sm-regular text-text-secondary">
        Document limit reached for the Sandbox plan.{' '}
        <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent data-disabled:text-text-disabled">
          Browse
        </FileDropTrigger>
      </p>
      <p className="system-xs-regular text-text-tertiary">Upgrade to upload more documents.</p>
    </FileDrop>
  )
}
