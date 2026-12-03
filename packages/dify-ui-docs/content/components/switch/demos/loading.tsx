import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'
import * as React from 'react'

let attempts = 0

function saveWebAppAccess(enabled: boolean) {
  attempts += 1
  const failed = attempts === 1
  return new Promise<boolean>((resolve, reject) => {
    setTimeout(() => (failed ? reject(new Error('Request timed out')) : resolve(enabled)), 1200)
  })
}

export function SwitchLoadingDemo() {
  const [enabled, setEnabled] = React.useState(false)
  const [saveFailed, setSaveFailed] = React.useState(false)
  const [isPending, startTransition] = React.useTransition()

  return (
    <Field
      name="webAppAccess"
      invalid={saveFailed}
      className="w-full max-w-96 gap-0.5 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3"
    >
      <FieldLabel className="flex w-full items-center justify-between gap-4">
        Public web app
        <Switch
          checked={enabled}
          loading={isPending}
          onCheckedChange={(nextEnabled) => {
            setSaveFailed(false)
            startTransition(async () => {
              try {
                const saved = await saveWebAppAccess(nextEnabled)
                startTransition(() => setEnabled(saved))
              } catch {
                startTransition(() => setSaveFailed(true))
              }
            })
          }}
        />
      </FieldLabel>
      <FieldDescription>Anyone with the link can chat with this app.</FieldDescription>
      <FieldError match={saveFailed}>The change was not saved. Try again.</FieldError>
    </Field>
  )
}
