import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { toast } from './notifications'

type ExportOutcome = 'success' | 'failure'

export function ToastPromiseDemo() {
  const [pending, setPending] = React.useState<ExportOutcome | null>(null)
  const timerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  const mountedRef = React.useRef(true)

  React.useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (timerRef.current) clearTimeout(timerRef.current)
    }
  }, [])

  const startExport = (outcome: ExportOutcome) => {
    setPending(outcome)
    const request = new Promise<string>((resolve, reject) => {
      timerRef.current = setTimeout(() => {
        timerRef.current = null
        if (outcome === 'failure') reject(new Error('The storage service is unavailable.'))
        else resolve('customer-support.yml')
      }, 1500)
    })

    toast
      .promise(request, {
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
      .finally(() => {
        if (mountedRef.current) setPending(null)
      })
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
