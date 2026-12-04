import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import * as React from 'react'

const tools = [
  { value: 'google-search', label: 'Google Search' },
  { value: 'wikipedia', label: 'Wikipedia' },
  { value: 'web-scraper', label: 'Web Scraper' },
  { value: 'code-interpreter', label: 'Code Interpreter' },
]

const toolValues = tools.map((tool) => tool.value)

export function CheckboxGroupParentDemo() {
  const [enabledTools, setEnabledTools] = React.useState(['google-search'])

  return (
    <Field name="agentTools" className="w-full max-w-80">
      <Fieldset
        render={
          <CheckboxGroup
            value={enabledTools}
            onValueChange={setEnabledTools}
            allValues={toolValues}
            className="grid gap-1"
          />
        }
      >
        <FieldsetLegend>Agent tools</FieldsetLegend>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Checkbox parent />
            All tools
          </FieldLabel>
        </FieldItem>
        {tools.map((tool) => (
          <FieldItem key={tool.value} className="ps-6">
            <FieldLabel className="flex items-center gap-2">
              <Checkbox value={tool.value} />
              {tool.label}
            </FieldLabel>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
