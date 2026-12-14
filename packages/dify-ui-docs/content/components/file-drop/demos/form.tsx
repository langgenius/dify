import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import * as React from 'react'

export function FileDropFormDemo() {
  const [file, setFile] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [status, setStatus] = React.useState<'idle' | 'installing' | 'installed'>('idle')
  const promptId = React.useId()
  const errorId = React.useId()
  const describedBy = error ? `${promptId} ${errorId}` : promptId
  const installTimeout = useTimeout()

  function install(selected: File) {
    setStatus('installing')
    setError(null)
    installTimeout.start(1000, () => {
      if (selected.size === 0) {
        setError(`${selected.name} is empty or damaged.`)
        setStatus('idle')
        return
      }
      setStatus('installed')
    })
  }

  return (
    <form
      aria-label="Install plugin"
      className="flex w-full max-w-md flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (status === 'installing') return
        if (!file) {
          setError('Choose a .difypkg file to install.')
          return
        }
        install(file)
      }}
    >
      <FileDrop
        accept=".difypkg"
        disabled={status === 'installing'}
        onFileSelect={(selected) => {
          setFile(selected)
          setError(null)
          setStatus('idle')
        }}
        onFilesReject={() => setError('Plugins are installed from a single .difypkg file.')}
        className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center transition-colors data-disabled:cursor-not-allowed data-disabled:border-divider-regular data-disabled:bg-background-section data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <p id={promptId} className="w-full truncate system-sm-regular text-text-secondary">
          {file ? file.name : 'Drop a .difypkg plugin package here'}
        </p>
        <FileDropTrigger render={<Button size="small" />} aria-describedby={describedBy}>
          {file ? 'Choose another package' : 'Choose package'}
        </FileDropTrigger>
      </FileDrop>
      {error && (
        <p id={errorId} role="alert" className="system-xs-regular text-text-destructive">
          {error}
        </p>
      )}
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {status === 'installed' && file ? `Installed ${file.name}` : ''}
        </span>
        <Button
          type="submit"
          variant="primary"
          loading={status === 'installing'}
          className="shrink-0"
        >
          Install plugin
        </Button>
      </div>
    </form>
  )
}
