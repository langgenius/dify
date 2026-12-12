import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import * as React from 'react'

type ExportOptions = {
  includeSecrets: boolean
  stripLogs: boolean
}

export function CheckboxHeroDemo() {
  const [exported, setExported] = React.useState<ExportOptions | null>(null)

  return (
    <Form<ExportOptions>
      aria-label="Export DSL options"
      className="flex w-full max-w-80 flex-col items-start gap-4"
      onChange={() => {
        if (exported) setExported(null)
      }}
      onFormSubmit={(values) => setExported(values)}
    >
      <div className="flex w-full flex-col gap-3">
        <Field name="includeSecrets">
          <FieldLabel className="flex items-start gap-2">
            <Checkbox className="mt-0.5" />
            Include secret environment variables
          </FieldLabel>
          <FieldDescription className="ps-6">
            Export secret values in plain text inside the DSL file.
          </FieldDescription>
        </Field>
        <Field name="stripLogs">
          <FieldLabel className="flex items-start gap-2">
            <Checkbox defaultChecked className="mt-0.5" />
            Strip past run logs
          </FieldLabel>
          <FieldDescription className="ps-6">
            Omit execution traces from the exported package.
          </FieldDescription>
        </Field>
      </div>
      <Button type="submit" size="small">
        Export DSL
      </Button>
      <p role="status" className={exported ? 'system-xs-regular text-text-tertiary' : 'sr-only'}>
        {exported
          ? `Exported with secrets ${exported.includeSecrets ? 'included' : 'excluded'} and run logs ${exported.stripLogs ? 'stripped' : 'kept'}.`
          : ''}
      </p>
    </Form>
  )
}
