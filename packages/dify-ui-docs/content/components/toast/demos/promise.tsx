import { Button } from '@langgenius/dify-ui/button'
import { toast } from './notifications'

function exportWorkflow(shouldFail: boolean) {
  return new Promise<string>((resolve, reject) => {
    setTimeout(() => {
      if (shouldFail) reject(new Error('The storage service is unavailable.'))
      else resolve('customer-support.yml')
    }, 1500)
  })
}

function startExport(shouldFail: boolean) {
  void toast
    .promise(exportWorkflow(shouldFail), {
      loading: 'Preparing export',
      success: (fileName) => ({
        title: 'Export complete',
        description: `${fileName} is ready to download.`,
      }),
      error: (error) => ({
        title: 'Export failed',
        description: error instanceof Error ? error.message : undefined,
      }),
    })
    .catch(() => undefined)
}

export function ToastPromiseDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button onClick={() => startExport(false)}>Export workflow</Button>
      <Button onClick={() => startExport(true)}>Export with an error</Button>
    </div>
  )
}
