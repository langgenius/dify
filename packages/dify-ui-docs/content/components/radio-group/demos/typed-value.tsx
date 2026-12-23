import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import * as React from 'react'

export function RadioGroupTypedValueDemo() {
  const [stream, setStream] = React.useState(true)

  return (
    <Field name="stream" className="w-full max-w-80">
      <Fieldset
        render={
          <RadioGroup<boolean>
            value={stream}
            onValueChange={setStream}
            className="flex-wrap gap-x-4 gap-y-1"
          />
        }
      >
        <FieldsetLegend className="w-full">Response mode</FieldsetLegend>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Radio<boolean> value={true} />
            Streaming
          </FieldLabel>
        </FieldItem>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Radio<boolean> value={false} />
            Blocking
          </FieldLabel>
        </FieldItem>
      </Fieldset>
      <FieldDescription>
        The API returns {stream ? 'server-sent events as tokens arrive' : 'one complete response'}.
      </FieldDescription>
    </Field>
  )
}
