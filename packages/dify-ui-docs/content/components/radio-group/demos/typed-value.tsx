import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import * as React from 'react'

export function RadioGroupTypedValueDemo() {
  const [stream, setStream] = React.useState(true)

  return (
    <div className="flex w-full max-w-80 flex-col items-start gap-2">
      <Field name="stream">
        <Fieldset
          render={
            <RadioGroup<boolean>
              value={stream}
              onValueChange={setStream}
              className="flex-wrap gap-x-4 gap-y-0"
            />
          }
        >
          <FieldsetLegend className="w-full">Response mode</FieldsetLegend>
          <FieldItem>
            <FieldLabel className="flex items-start gap-2">
              <Radio<boolean> value={true} className="mt-0.5" />
              Streaming
            </FieldLabel>
          </FieldItem>
          <FieldItem>
            <FieldLabel className="flex items-start gap-2">
              <Radio<boolean> value={false} className="mt-0.5" />
              Blocking
            </FieldLabel>
          </FieldItem>
        </Fieldset>
      </Field>
      <p className="system-xs-regular text-text-tertiary">
        The API returns {stream ? 'server-sent events as tokens arrive' : 'one complete response'}.
      </p>
    </div>
  )
}
