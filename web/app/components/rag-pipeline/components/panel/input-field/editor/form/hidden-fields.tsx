import { useSelector } from '@tanstack/react-form'
import * as React from 'react'
import { withForm } from '@/app/components/base/form'
import InputField from '@/app/components/base/form/form-scenarios/input-field/field'
import { useHiddenConfigurations } from './hooks'

type HiddenFieldsFormValues = Record<string, unknown> & {
  options?: string[]
}

const defaultFormValues: HiddenFieldsFormValues = {}

const HiddenFields = withForm({
  defaultValues: defaultFormValues,
  render: function Render({ form }) {
    const options = useSelector(form.store, (state) => state.values.options)

    const hiddenConfigurations = useHiddenConfigurations({
      options,
    })

    return (
      <>
        {hiddenConfigurations.map((config) => {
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

export default HiddenFields
