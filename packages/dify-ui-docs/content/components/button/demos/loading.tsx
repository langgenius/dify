import { Button } from '@langgenius/dify-ui/button'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import * as React from 'react'

export function ButtonLoadingDemo() {
  const [saving, setSaving] = React.useState(false)
  const labelId = React.useId()
  const timeout = useTimeout()

  return (
    <Button
      variant="primary"
      loading={saving}
      aria-labelledby={labelId}
      onClick={() => {
        setSaving(true)
        timeout.start(2000, () => setSaving(false))
      }}
    >
      <span id={labelId}>{saving ? 'Saving…' : 'Save'}</span>
    </Button>
  )
}
