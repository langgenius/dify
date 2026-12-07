import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'
import * as React from 'react'

export function SwitchLoadingDemo() {
  const [enabled, setEnabled] = React.useState(false)
  const [pending, setPending] = React.useState(false)
  const [saveFailed, setSaveFailed] = React.useState(false)
  const attemptsRef = React.useRef(0)
  const timerRef = React.useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  React.useEffect(() => {
    return () => clearTimeout(timerRef.current)
  }, [])

  function handleCheckedChange(nextEnabled: boolean) {
    if (pending) return
    attemptsRef.current += 1
    const shouldFail = attemptsRef.current === 1
    setSaveFailed(false)
    setPending(true)

    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => {
      setPending(false)
      if (shouldFail) {
        setSaveFailed(true)
      } else {
        setEnabled(nextEnabled)
      }
    }, 1200)
  }

  return (
    <Field name="webAppAccess" invalid={saveFailed} className="w-full max-w-sm gap-0.5">
      <FieldLabel className="flex w-full items-center justify-between gap-4">
        Public web app
        <Switch checked={enabled} loading={pending} onCheckedChange={handleCheckedChange} />
      </FieldLabel>
      <FieldDescription>Anyone with the link can chat with this app.</FieldDescription>
      <FieldError match={saveFailed}>The change was not saved. Try again.</FieldError>
    </Field>
  )
}
