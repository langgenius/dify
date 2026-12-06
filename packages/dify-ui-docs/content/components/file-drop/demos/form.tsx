import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import * as React from 'react'

export function FileDropFormDemo() {
  const [file, setFile] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [status, setStatus] = React.useState<'idle' | 'installing' | 'installed'>('idle')
  const errorId = React.useId()
  const timerRef = React.useRef<number | null>(null)

  React.useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    }
  }, [])

  function install(selected: File) {
    setStatus('installing')
    setError(null)
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null
      if (selected.size === 0) {
        setError(`${selected.name} is empty or damaged.`)
        setStatus('idle')
        return
      }
      setStatus('installed')
    }, 1000)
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
        render={<section aria-label="Plugin package upload" />}
        className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center transition-colors data-disabled:cursor-not-allowed data-disabled:border-divider-regular data-disabled:bg-background-section data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <p className="w-full truncate system-sm-regular text-text-secondary">
          {file ? file.name : 'Drop a .difypkg plugin package here'}
        </p>
        <FileDropTrigger
          render={<Button size="small" />}
          aria-describedby={error ? errorId : undefined}
        >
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
