import { Alert, AlertClose, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function AlertDismissibleDemo() {
  const [visible, setVisible] = React.useState(true)
  const focusOnMountRef = React.useRef(false)

  const toggle = (nextVisible: boolean) => {
    focusOnMountRef.current = true
    setVisible(nextVisible)
  }
  const focusOnMount = (node: HTMLElement | null) => {
    if (node && focusOnMountRef.current) {
      focusOnMountRef.current = false
      node.focus()
    }
  }

  if (!visible) {
    return (
      <Button ref={focusOnMount} onClick={() => toggle(true)}>
        Show notice again
      </Button>
    )
  }

  return (
    <Alert ref={focusOnMount} tabIndex={-1} type="info" className="w-full max-w-90">
      <AlertTitle>
        This sample app has limited trial messages. Create your own copy to keep using it.
      </AlertTitle>
      <AlertClose aria-label="Dismiss notice" onClick={() => toggle(false)} />
    </Alert>
  )
}
