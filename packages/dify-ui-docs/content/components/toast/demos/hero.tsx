import { Button } from '@langgenius/dify-ui/button'
import { Toaster } from '@langgenius/dify-ui/toast'
import * as React from 'react'
import { manager, toast } from './notifications'

export function ToastHeroDemo() {
  const versionRef = React.useRef(0)

  React.useEffect(() => {
    return () => {
      toast.dismiss()
    }
  }, [])

  return (
    <React.Fragment>
      <Toaster toastManager={manager} />
      <Button
        variant="primary"
        onClick={() => {
          versionRef.current += 1
          toast.success(`Workflow v${versionRef.current} published`, {
            description: 'The new version is now serving API requests.',
          })
        }}
      >
        Publish workflow
      </Button>
    </React.Fragment>
  )
}
