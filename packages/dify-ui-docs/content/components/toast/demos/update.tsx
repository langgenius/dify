import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { toast } from './notifications'

type ImportJob = {
  toastId: string
  complete: boolean
}

export function ToastUpdateDemo() {
  const [job, setJob] = React.useState<ImportJob | null>(null)
  const activeToastIdRef = React.useRef<string | null>(null)

  React.useEffect(() => {
    return () => {
      if (activeToastIdRef.current) {
        toast.dismiss(activeToastIdRef.current)
        activeToastIdRef.current = null
      }
    }
  }, [])

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        disabled={job !== null}
        onClick={() => {
          const toastId = toast.info('Import queued', {
            description: 'Records are imported in the background.',
            timeout: 0,
            onClose: () => {
              if (activeToastIdRef.current === toastId) activeToastIdRef.current = null
              setJob(null)
            },
          })
          activeToastIdRef.current = toastId
          setJob({ toastId, complete: false })
        }}
      >
        Queue import
      </Button>
      <Button
        disabled={job === null || job.complete}
        onClick={() => {
          if (!job) return
          toast.update(job.toastId, {
            type: 'success',
            title: 'Import complete',
            description: '128 records imported.',
            timeout: 5000,
          })
          setJob({ ...job, complete: true })
        }}
      >
        Complete import
      </Button>
      <Button
        disabled={job === null}
        onClick={() => {
          if (job) toast.dismiss(job.toastId)
        }}
      >
        Dismiss
      </Button>
    </div>
  )
}
