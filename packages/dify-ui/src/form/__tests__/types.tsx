import type {
  FormActions,
  FormProps,
  FormSubmitEventDetails,
  FormSubmitEventReason,
} from '@langgenius/dify-ui/form'
import { Form } from '@langgenius/dify-ui/form'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

type WorkspaceFormValues = {
  name: string
  features: string[]
}

export function formTypeContracts(formRef: React.Ref<HTMLFormElement>) {
  expectTypeOf<FormSubmitEventReason>().toEqualTypeOf<'none'>()
  expectTypeOf<FormActions>().toEqualTypeOf<{ validate: (fieldName?: string) => void }>()
  expectTypeOf<FormProps['errors']>().toEqualTypeOf<Record<string, string | string[]> | undefined>()
  expectTypeOf<FormProps['validationMode']>().toEqualTypeOf<
    'onSubmit' | 'onBlur' | 'onChange' | undefined
  >()
  expectTypeOf<
    Parameters<NonNullable<FormProps<WorkspaceFormValues>['onFormSubmit']>>[0]
  >().toEqualTypeOf<WorkspaceFormValues>()

  const actionsRef = React.createRef<FormActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<NonNullable<FormProps['actionsRef']>['current']>()
  actionsRef.current?.validate()
  actionsRef.current?.validate('name')

  const typedForm = (
    <Form<WorkspaceFormValues>
      ref={formRef}
      actionsRef={actionsRef}
      validationMode="onBlur"
      errors={{
        name: 'Name is required.',
        features: ['Select at least one feature.'],
      }}
      onFormSubmit={(formValues, details) => {
        expectTypeOf(formValues).toEqualTypeOf<WorkspaceFormValues>()
        expectTypeOf(details).toEqualTypeOf<FormSubmitEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<FormSubmitEventReason>()
        expectTypeOf(details.event).toEqualTypeOf<Event>()
      }}
      className={() => 'grid gap-4'}
      style={() => ({ display: 'grid' })}
    />
  )

  const defaultForm = (
    <Form
      validationMode="onChange"
      onFormSubmit={(formValues, details) => {
        expectTypeOf(formValues).toEqualTypeOf<
          Parameters<NonNullable<FormProps['onFormSubmit']>>[0]
        >()
        expectTypeOf(details).toEqualTypeOf<FormSubmitEventDetails>()
      }}
    />
  )

  // @ts-expect-error validate accepts an optional field name string.
  actionsRef.current?.validate(123)

  const wrongActionsRef = React.createRef<string>()
  // @ts-expect-error actionsRef must reference FormActions | null.
  const invalidActionsRef = <Form actionsRef={wrongActionsRef} />

  const wrongSubmitValues = (
    <Form<WorkspaceFormValues>
      // @ts-expect-error onFormSubmit receives the FormValues generic type.
      onFormSubmit={(values: { name: number }) => values}
    />
  )

  const invalidGenericForm = (
    // @ts-expect-error FormValues must extend Record<string, any>.
    <Form<string> />
  )

  const submitCancelUnsupported = (
    <Form
      onFormSubmit={(_values, details) => {
        // @ts-expect-error FormSubmitEventDetails is a generic event without cancel().
        void details.cancel
      }}
    />
  )

  // @ts-expect-error Form errors map field names to string or string[].
  const invalidErrorNumber = <Form errors={{ name: 123 }} />

  // @ts-expect-error Form errors do not accept nested error objects.
  const invalidErrorObject = <Form errors={{ name: { message: 'Required' } }} />

  // @ts-expect-error validationMode only allows onSubmit, onBlur, or onChange.
  const invalidValidationMode = <Form validationMode="onFocus" />

  return {
    defaultForm,
    invalidActionsRef,
    invalidErrorNumber,
    invalidErrorObject,
    invalidGenericForm,
    invalidValidationMode,
    submitCancelUnsupported,
    typedForm,
    wrongSubmitValues,
  }
}
