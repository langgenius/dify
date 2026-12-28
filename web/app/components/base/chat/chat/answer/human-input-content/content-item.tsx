import type { ContentItemProps } from './type'
import { memo } from 'react'
import { Markdown } from '@/app/components/base/markdown'
import HumanInputFieldRenderer from './field-renderer'

const extractFieldName = (str: string): string => {
  const outputVarRegex = /\{\{#\$output\.([^#]+)#\}\}/
  const match = outputVarRegex.exec(str)
  return match ? match[1]! : ''
}

const ContentItem = ({ content, formInputFields, inputs, onInputChange }: ContentItemProps) => {
  const isInputField = (field: string) => {
    const outputVarRegex = /\{\{#\$output\.[^#]+#\}\}/
    return outputVarRegex.test(field)
  }

  const fieldName = extractFieldName(content)

  const formInputField = formInputFields.find((field) => field.output_variable_name === fieldName)

  if (!isInputField(content)) {
    return <Markdown content={content} />
  }

  if (!formInputField) return null

  return (
    <div className="py-3">
      <HumanInputFieldRenderer
        field={formInputField}
        value={inputs[fieldName]}
        onChange={(value) => onInputChange(fieldName, value)}
      />
    </div>
  )
}

export default memo(ContentItem)
