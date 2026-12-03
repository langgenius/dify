import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import * as React from 'react'

async function installPlugin(file: File) {
  await new Promise((resolve) => setTimeout(resolve, 1000))
  if (file.size === 0) return { code: 'invalid_package' as const }
  return { code: 'ok' as const }
}

export function FileDropFormDemo() {
  const [file, setFile] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [status, setStatus] = React.useState<'idle' | 'installing' | 'installed'>('idle')
  const errorId = React.useId()

  async function install(selected: File) {
    setStatus('installing')
    setError(null)
    try {
      const result = await installPlugin(selected)
      if (result.code === 'invalid_package') {
        setError(`${selected.name} is empty or damaged.`)
        setStatus('idle')
        return
      }
      setStatus('installed')
    } catch {
      setError('Could not install the plugin. Try again.')
      setStatus('idle')
    }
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
        void install(file)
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
        className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center transition-colors data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <p className="system-sm-regular text-text-secondary">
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
      <div className="flex items-center justify-end gap-3">
        <span role="status" className="system-xs-regular text-text-success">
          {status === 'installed' && file ? `${file.name} installed` : ''}
        </span>
        <Button type="submit" variant="primary" loading={status === 'installing'}>
          Install plugin
        </Button>
      </div>
    </form>
  )
}
