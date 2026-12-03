import { Button } from '@langgenius/dify-ui/button'
import { Toaster } from '@langgenius/dify-ui/toast'
import * as React from 'react'
import { manager, toast } from './notifications'

export function ToastHeroDemo() {
  return (
    <React.Fragment>
      <Toaster toastManager={manager} />
      <Button
        variant="primary"
        onClick={() => {
          toast.success('Workflow published', {
            description: 'The new version is now serving API requests.',
          })
        }}
      >
        Publish workflow
      </Button>
    </React.Fragment>
  )
}
