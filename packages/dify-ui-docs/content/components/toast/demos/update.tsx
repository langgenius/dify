import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { toast } from './notifications'

export function ToastUpdateDemo() {
  const [importId, setImportId] = React.useState<string | null>(null)

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        disabled={importId !== null}
        onClick={() => {
          setImportId(
            toast.info('Import queued', {
              description: 'Records are imported in the background.',
              timeout: 0,
              onClose: () => setImportId(null),
            }),
          )
        }}
      >
        Queue import
      </Button>
      <Button
        disabled={importId === null}
        onClick={() => {
          if (importId)
            toast.update(importId, {
              type: 'success',
              title: 'Import complete',
              description: '128 records imported.',
            })
        }}
      >
        Complete import
      </Button>
      <Button
        disabled={importId === null}
        onClick={() => {
          if (importId) toast.dismiss(importId)
        }}
      >
        Dismiss
      </Button>
    </div>
  )
}
