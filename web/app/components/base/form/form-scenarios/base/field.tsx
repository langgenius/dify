import type { BaseConfiguration } from './types'
import { useSelector } from '@tanstack/react-form'
import { withForm } from '../..'
import { BaseFieldType } from './types'

const defaultFormValues: Record<string, unknown> = {}

type BaseFieldProps = {
  config: BaseConfiguration
}

const BaseField = withForm({
  defaultValues: defaultFormValues,
  props: {} as BaseFieldProps,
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
      options,
      required,
      showOptional,
      popupProps,
      allowedFileExtensions,
      allowedFileTypes,
      allowedFileUploadMethods,
      maxLength,
      unit,
    } = config

    const isAllConditionsMet = useSelector(form.store, (state) => {
      const fieldValues = state.values
      if (!showConditions.length) return true
      return showConditions.every((condition) => {
        const { variable, value } = condition
        const fieldValue = fieldValues[variable]
        return fieldValue === value
      })
    })

    if (!isAllConditionsMet) return <></>

    if (type === BaseFieldType.textInput) {
      return (
        <form.AppField name={variable}>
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

    if (type === BaseFieldType.paragraph) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.TextAreaField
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

    if (type === BaseFieldType.numberInput) {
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
              unit={unit}
            />
          )}
        </form.AppField>
      )
    }

    if (type === BaseFieldType.checkbox) {
      return (
        <form.AppField name={variable}>
          {(field) => <field.CheckboxField label={label} />}
        </form.AppField>
      )
    }

    if (type === BaseFieldType.select) {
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

    if (type === BaseFieldType.file) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.FileUploaderField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              fileConfig={{
                allowed_file_extensions: allowedFileExtensions,
                allowed_file_types: allowedFileTypes,
                allowed_file_upload_methods: allowedFileUploadMethods,
                number_limits: 1,
              }}
            />
          )}
        </form.AppField>
      )
    }

    if (type === BaseFieldType.fileList) {
      return (
        <form.AppField name={variable}>
          {(field) => (
            <field.FileUploaderField
              label={label}
              labelOptions={{
                tooltip,
                isRequired: required,
                showOptional,
              }}
              fileConfig={{
                allowed_file_extensions: allowedFileExtensions,
                allowed_file_types: allowedFileTypes,
                allowed_file_upload_methods: allowedFileUploadMethods,
                number_limits: maxLength,
              }}
            />
          )}
        </form.AppField>
      )
    }

    return <></>
  },
})

export default BaseField
