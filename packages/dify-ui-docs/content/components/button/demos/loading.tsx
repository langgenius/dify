import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function ButtonLoadingDemo() {
  const [saving, setSaving] = React.useState(false)
  const labelId = React.useId()

  return (
    <Button
      variant="primary"
      loading={saving}
      aria-labelledby={labelId}
      onClick={() => {
        setSaving(true)
        setTimeout(() => setSaving(false), 2000)
      }}
    >
      <span id={labelId}>{saving ? 'Saving' : 'Save'}</span>
    </Button>
  )
}
