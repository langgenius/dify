import * as React from 'react'
import { useCallback } from 'react'
import { withForm } from '@/app/components/base/form'
import InputField from '@/app/components/base/form/form-scenarios/input-field/field'
import { useConfigurations } from './hooks'

const defaultFormValues: Record<string, unknown> = {}

type InitialFieldsProps = {
  supportFile: boolean
}

const InitialFields = withForm({
  defaultValues: defaultFormValues,
  props: {} as InitialFieldsProps,
  render: function Render({ form, supportFile }) {
    const getFieldValue = useCallback(
      (fieldName: string) => {
        return form.getFieldValue(fieldName)
      },
      [form],
    )

    const setFieldValue = useCallback(
      (fieldName: string, value: unknown) => {
        form.setFieldValue(fieldName, value)
      },
      [form],
    )

    const initialConfigurations = useConfigurations({
      getFieldValue,
      setFieldValue,
      supportFile,
    })

    return (
      <>
        {initialConfigurations.map((config) => {
          const conditionKey = config.showConditions
            .map((condition) => `${condition.variable}:${String(condition.value)}`)
            .join(',')
          return (
            <InputField
              key={`${config.variable}-${config.type}-${conditionKey}`}
              form={form}
              config={config}
            />
          )
        })}
      </>
    )
  },
})

export default InitialFields
