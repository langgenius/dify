import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function ButtonLoadingDemo() {
  const [saving, setSaving] = React.useState(false)
  const labelId = React.useId()
  const timerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null)

  React.useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current)
    }
  }, [])

  return (
    <Button
      variant="primary"
      loading={saving}
      aria-labelledby={labelId}
      onClick={() => {
        setSaving(true)
        timerRef.current = setTimeout(() => setSaving(false), 2000)
      }}
    >
      <span id={labelId}>{saving ? 'Saving…' : 'Save'}</span>
    </Button>
  )
}
