import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

export function FormHeroDemo() {
  const [appName, setAppName] = React.useState('Customer support bot')

  return (
    <Form<{ appName: string }>
      aria-label="Rename app"
      className="grid w-80 gap-4"
      onFormSubmit={(values) => setAppName(values.appName)}
    >
      <Field name="appName">
        <FieldLabel>App name</FieldLabel>
        <Input required defaultValue={appName} autoComplete="off" />
        <FieldError match="valueMissing">Enter an app name.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="truncate system-xs-regular text-text-tertiary">
          Saved as {appName}
        </span>
        <Button type="submit" variant="primary">
          Save
        </Button>
      </div>
    </Form>
  )
}
