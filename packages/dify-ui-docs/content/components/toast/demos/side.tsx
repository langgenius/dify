import { Button } from '@langgenius/dify-ui/button'
import { createToast, createToastManager, Toaster } from '@langgenius/dify-ui/toast'
import * as React from 'react'

export function ToastSideDemo() {
  const [bottomManager] = React.useState(createToastManager)
  const bottomToast = React.useMemo(() => createToast(bottomManager), [bottomManager])
  const countRef = React.useRef(0)

  React.useEffect(() => {
    return () => {
      bottomToast.dismiss()
    }
  }, [bottomToast])

  return (
    <React.Fragment>
      <Toaster
        toastManager={bottomManager}
        side="bottom"
        labels={{ notifications: 'Bottom notifications' }}
      />
      <Button
        onClick={() => {
          countRef.current += 1
          bottomToast.info(`Log export #${countRef.current} ready`, {
            description: 'The archive is ready to download from the bottom corner.',
          })
        }}
      >
        Show bottom toast
      </Button>
    </React.Fragment>
  )
}
