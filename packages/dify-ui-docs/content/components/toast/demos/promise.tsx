import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { toast } from './notifications'

type ExportOutcome = 'success' | 'failure'

function exportWorkflow(outcome: ExportOutcome) {
  return new Promise<string>((resolve, reject) => {
    setTimeout(() => {
      if (outcome === 'failure') reject(new Error('The storage service is unavailable.'))
      else resolve('customer-support.yml')
    }, 1500)
  })
}

export function ToastPromiseDemo() {
  const [pending, setPending] = React.useState<ExportOutcome | null>(null)

  const startExport = (outcome: ExportOutcome) => {
    setPending(outcome)
    toast
      .promise(exportWorkflow(outcome), {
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
      .finally(() => setPending(null))
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        loading={pending === 'success'}
        disabled={pending === 'failure'}
        onClick={() => startExport('success')}
      >
        Export workflow
      </Button>
      <Button
        loading={pending === 'failure'}
        disabled={pending === 'success'}
        onClick={() => startExport('failure')}
      >
        Export with an error
      </Button>
    </div>
  )
}
