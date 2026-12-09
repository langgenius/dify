import type { InputFieldConfiguration } from './types'
import { useSelector } from '@tanstack/react-form'
import { withForm } from '../..'
import { InputFieldType } from './types'

const defaultFormValues: Record<string, unknown> = {}

type InputFieldProps = {
  config: InputFieldConfiguration
}

const InputField = withForm({
  defaultValues: defaultFormValues,
  props: {} as InputFieldProps,
  render: function Render({ form, config }) {
    const {
      type,
      label,
      placeholder,
      variable,
      tooltip,
      showConditions,
      max,
      min,
      required,
      showOptional,
      supportFile,
      description,
      options,
      listeners,
      popupProps,
    } = config

    const isAllConditionsMet = useSelector(form.store, (state) => {
      const fieldValues = state.values
      return showConditions.every((condition) => {
        const { variable, value } = condition
        const fieldValue = fieldValues[variable]
        return fieldValue === value
      })
    })

    if (!isAllConditionsMet) return <></>

    if (type === InputFieldType.textInput) {
      return (
        <form.AppField name={variable} listeners={listeners}>
          {(field) => (
            <field.TextField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              placeholder={placeholder}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.numberInput) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.NumberInputField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              placeholder={placeholder}
              max={max}
              min={min}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.numberSlider) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.NumberSliderField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              description={description}
              max={max}
              min={min}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.checkbox) {
      return (
        <form.AppField name={variable}>
          {(field) => <field.CheckboxField label={label} />}
        </form.AppField>
      )
    }

    if (type === InputFieldType.select) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.SelectField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              options={options!}
              popupProps={popupProps}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.inputTypeSelect) {
      return (
        <form.AppField name={variable} listeners={listeners}>
          {(field) => (
            <field.InputTypeSelectField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              supportFile={!!supportFile}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.uploadMethod) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.UploadMethodField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.fileTypes) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.FileTypesField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
            />
          )}
        </form.AppField>
      )
    }

    if (type === InputFieldType.options) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.OptionsField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
            />
          )}
        </form.AppField>
      )
    }

    return <></>
  },
})

export default InputField
