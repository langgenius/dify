import type { AnyFieldApi, AnyFormApi } from '@tanstack/react-form'
import type { ReactNode } from 'react'
import type { BaseFieldProps } from './base-field'
import type {
  FieldState,
  FormRef,
  FormSchema,
  SetFieldsParam,
} from '@/app/components/base/form/types'
import { cn } from '@langgenius/dify-ui/cn'
import { useForm, useSelector } from '@tanstack/react-form'
import { isEqual } from 'es-toolkit/predicate'
import { Fragment, memo, useCallback, useImperativeHandle, useMemo, useRef, useState } from 'react'
import { useGetFormValues } from '@/app/components/base/form/hooks/use-get-form-values'
import { useGetValidators } from '@/app/components/base/form/hooks/use-get-validators'
import { FormItemValidateStatusEnum } from '@/app/components/base/form/types'
import { matchesShowOn } from '../../utils/show-on'
import BaseField from './base-field'

export type BaseFormProps = {
  id?: string
  formSchemas?: FormSchema[]
  defaultValues?: Record<string, any>
  /**
   * The values the server returned for the record being edited, with its secrets masked.
   * `getFormValues` then sends unchanged secrets as the placeholder the server restores them from.
   * Once the form is touched it ignores newer ones, so a refetch cannot make a mask look like an
   * edit. Omit it when creating, and for an endpoint that does not restore secrets.
   */
  savedValues?: Record<string, unknown> | null
  formClassName?: string
  ref?: FormRef
  disabled?: boolean
  formFromProps?: AnyFormApi
  onChange?: (field: string, value: any) => void
  onSubmit?: (e: React.SubmitEvent<HTMLFormElement>) => void
  preventDefaultSubmit?: boolean
  renderAfterField?: (schema: FormSchema) => ReactNode
} & Pick<
  BaseFieldProps,
  'fieldClassName' | 'labelClassName' | 'inputContainerClassName' | 'inputClassName'
>

const EMPTY_FORM_SCHEMAS: FormSchema[] = []

const BaseForm = ({
  id,
  formSchemas = EMPTY_FORM_SCHEMAS,
  defaultValues,
  savedValues,
  formClassName,
  fieldClassName,
  labelClassName,
  inputContainerClassName,
  inputClassName,
  ref,
  disabled,
  formFromProps,
  onChange,
  onSubmit,
  preventDefaultSubmit = false,
  renderAfterField,
}: BaseFormProps) => {
  const initialDefaultValues = useMemo(() => {
    if (defaultValues) return defaultValues

    return formSchemas.reduce(
      (acc, schema) => {
        if (schema.default !== undefined) acc[schema.name] = schema.default
        return acc
      },
      {} as Record<string, any>,
    )
  }, [defaultValues, formSchemas])
  const formFromHook = useForm({
    defaultValues: initialDefaultValues,
  })
  const form: any = formFromProps || formFromHook
  const formElementRef = useRef<HTMLFormElement>(null)
  // An untouched form takes over new default values and a touched one keeps its own, so the saved
  // values it compares with do the same.
  const isTouched = useSelector(form.store, (s: { isTouched: boolean }) => s.isTouched)
  const [baseline, setBaseline] = useState(savedValues)
  if (!isTouched && !isEqual(baseline, savedValues)) setBaseline(savedValues)
  const focusInvalidField = useCallback(
    (name: string) => {
      form.setFieldMeta(name, (meta: AnyFieldApi['state']['meta']) => ({
        ...meta,
        isTouched: true,
      }))
      const fieldElement = Array.from(
        formElementRef.current?.querySelectorAll<HTMLElement>('[data-form-field]') ?? [],
      ).find((element) => element.dataset.formField === name)
      fieldElement
        ?.querySelector<HTMLElement>(
          'input:not([type="hidden"]):not(:disabled), button:not(:disabled), textarea:not(:disabled), [role="checkbox"]:not([aria-disabled="true"]), [role="radio"]:not([aria-disabled="true"])',
        )
        ?.focus()
    },
    [form],
  )
  const { getFormValues } = useGetFormValues(
    form,
    formSchemas,
    focusInvalidField,
    baseline ?? undefined,
  )
  const { getValidators } = useGetValidators()

  const [fieldStates, setFieldStates] = useState<Record<string, FieldState>>({})

  const showOnValues = useSelector(form.store, (s: any) => {
    const result: Record<string, any> = {}
    formSchemas.forEach((schema) => {
      const { show_on } = schema
      if (show_on?.length) {
        show_on.forEach((condition) => {
          result[condition.variable] = s.values[condition.variable]
        })
      }
    })
    return result
  })

  const setFields = useCallback(
    (fields: SetFieldsParam[]) => {
      const newFieldStates: Record<string, FieldState> = { ...fieldStates }

      for (const field of fields) {
        const { name, value, errors, warnings, validateStatus, help } = field

        if (value !== undefined) form.setFieldValue(name, value)

        let finalValidateStatus = validateStatus
        if (!finalValidateStatus) {
          if (errors && errors.length > 0) finalValidateStatus = FormItemValidateStatusEnum.Error
          else if (warnings && warnings.length > 0)
            finalValidateStatus = FormItemValidateStatusEnum.Warning
        }

        newFieldStates[name] = {
          validateStatus: finalValidateStatus,
          help,
          errors,
          warnings,
        }
      }

      setFieldStates(newFieldStates)
    },
    [form, fieldStates],
  )

  useImperativeHandle(ref, () => {
    return {
      getForm() {
        return form
      },
      getFormValues: (option) => {
        return getFormValues(option)
      },
      setFields,
    }
  }, [form, getFormValues, setFields])

  const renderField = useCallback(
    (field: AnyFieldApi) => {
      const formSchema = formSchemas?.find((schema) => schema.name === field.name)

      if (formSchema) {
        return (
          <BaseField
            field={field}
            formSchema={formSchema}
            fieldClassName={fieldClassName ?? formSchema.fieldClassName}
            labelClassName={labelClassName ?? formSchema.labelClassName}
            inputContainerClassName={inputContainerClassName}
            inputClassName={inputClassName}
            disabled={disabled}
            onChange={onChange}
            fieldState={fieldStates[field.name]}
          />
        )
      }

      return null
    },
    [
      formSchemas,
      fieldClassName,
      labelClassName,
      inputContainerClassName,
      inputClassName,
      disabled,
      onChange,
      fieldStates,
    ],
  )

  const renderFieldWrapper = useCallback(
    (formSchema: FormSchema) => {
      const validators = getValidators(formSchema)
      const { name, show_on } = formSchema

      if (!matchesShowOn(show_on, showOnValues)) return null

      return (
        <Fragment key={name}>
          <form.Field name={name} validators={validators}>
            {renderField}
          </form.Field>
          {renderAfterField?.(formSchema)}
        </Fragment>
      )
    },
    [renderField, form, getValidators, showOnValues, renderAfterField],
  )

  if (!formSchemas?.length) return null

  const handleSubmit = (e: React.SubmitEvent<HTMLFormElement>) => {
    if (preventDefaultSubmit) {
      e.preventDefault()
      e.stopPropagation()
    }
    onSubmit?.(e)
  }

  return (
    <form id={id} ref={formElementRef} className={cn(formClassName)} onSubmit={handleSubmit}>
      {formSchemas.map(renderFieldWrapper)}
    </form>
  )
}

export default memo(BaseForm)
