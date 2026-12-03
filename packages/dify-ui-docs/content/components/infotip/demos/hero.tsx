import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import * as React from 'react'

export function InfotipHeroDemo() {
  const labelId = React.useId()

  return (
    <div className="w-full max-w-80 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <Field name="chunkOverlap">
        <div className="flex items-center gap-1">
          <FieldLabel id={labelId}>Chunk overlap</FieldLabel>
          <Infotip>
            <InfotipTrigger aria-labelledby={labelId} />
            <InfotipContent aria-labelledby={labelId} className="w-60">
              Repeats the end of each chunk at the start of the next one, so sentences that cross a
              boundary keep their context.
            </InfotipContent>
          </Infotip>
        </div>
        <InputGroup>
          <InputGroupInput type="number" min={0} max={200} defaultValue={50} />
          <InputGroupAddon align="inline-end">tokens</InputGroupAddon>
        </InputGroup>
      </Field>
    </div>
  )
}
