'use client'

import { Field as BaseField } from '@base-ui/react/field'
import { cn } from '../cn'
import { FieldDisabledContext, useFieldDisabled } from '../internal/field-disabled'
import { formLabelClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

type FieldActions = BaseField.Root.Actions

type FieldProps = BaseField.Root.Props

/**
 * Groups a form control with its label, description, error message, and validation state.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Field](https://base-ui.com/react/components/field)
 */
function Field({ className, disabled, children, ...props }: FieldProps) {
  const inheritedDisabled = useFieldDisabled()
  const isDisabled = inheritedDisabled || Boolean(disabled)

  return (
    <FieldDisabledContext.Provider value={isDisabled}>
      <BaseField.Root
        disabled={disabled}
        className={(state) =>
          cn('group/field grid min-w-0 gap-1', resolveClassName(className, state))
        }
        {...props}
      >
        {children}
      </BaseField.Root>
    </FieldDisabledContext.Provider>
  )
}

type FieldItemProps = BaseField.Item.Props

function FieldItem({ className, ...props }: FieldItemProps) {
  return (
    <BaseField.Item
      className={(state) => cn('grid min-w-0 gap-1', resolveClassName(className, state))}
      {...props}
    />
  )
}

type FieldLabelProps = BaseField.Label.Props

function FieldLabel({ className, ...props }: FieldLabelProps) {
  return (
    <BaseField.Label
      className={(state) => cn(formLabelClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type FieldDescriptionProps = BaseField.Description.Props

function FieldDescription({ className, ...props }: FieldDescriptionProps) {
  return (
    <BaseField.Description
      className={(state) =>
        cn('py-0.5 body-xs-regular text-text-tertiary', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type FieldErrorProps = BaseField.Error.Props

function FieldError({ className, ...props }: FieldErrorProps) {
  return (
    <BaseField.Error
      className={(state) =>
        cn('py-0.5 body-xs-regular text-text-destructive', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type FieldValidityProps = BaseField.Validity.Props

const FieldValidity = BaseField.Validity

export { Field, FieldDescription, FieldError, FieldItem, FieldLabel, FieldValidity }

export type {
  FieldActions,
  FieldDescriptionProps,
  FieldErrorProps,
  FieldItemProps,
  FieldLabelProps,
  FieldProps,
  FieldValidityProps,
}
