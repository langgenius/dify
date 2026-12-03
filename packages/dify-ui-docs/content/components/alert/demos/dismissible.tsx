import { Alert, AlertClose, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function AlertDismissibleDemo() {
  const [visible, setVisible] = React.useState(true)

  if (!visible) return <Button onClick={() => setVisible(true)}>Show notice again</Button>

  return (
    <Alert type="info" className="w-90">
      <AlertTitle>
        This sample app has limited trial messages. Create your own copy to keep using it.
      </AlertTitle>
      <AlertClose aria-label="Dismiss notice" onClick={() => setVisible(false)} />
    </Alert>
  )
}
