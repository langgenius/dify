'use client'

import type * as React from 'react'
import { Checkbox as BaseCheckbox } from '@base-ui/react/checkbox'
import { cn } from '../cn'
import { checkedControlFocusClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'

const checkboxRootClassName = cn(
  'inline-flex size-4 shrink-0 touch-manipulation items-center justify-center rounded-sm shadow-xs shadow-shadow-shadow-3',
  'border border-components-checkbox-border bg-components-checkbox-bg-unchecked text-components-checkbox-icon',
  'hover:border-components-checkbox-border-hover hover:bg-components-checkbox-bg-unchecked-hover',
  checkedControlFocusClassName,
  'data-checked:border-transparent data-checked:bg-components-checkbox-bg data-checked:hover:bg-components-checkbox-bg-hover',
  'data-indeterminate:border-transparent data-indeterminate:bg-components-checkbox-bg data-indeterminate:hover:bg-components-checkbox-bg-hover',
  'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:border-components-checkbox-border data-readonly:not-data-disabled:hover:bg-components-checkbox-bg-unchecked',
  'data-readonly:not-data-disabled:data-checked:hover:border-transparent data-readonly:not-data-disabled:data-checked:hover:bg-components-checkbox-bg',
  'data-readonly:not-data-disabled:data-indeterminate:hover:border-transparent data-readonly:not-data-disabled:data-indeterminate:hover:bg-components-checkbox-bg',
  'data-disabled:cursor-not-allowed data-disabled:border-components-checkbox-border-disabled data-disabled:bg-components-checkbox-bg-disabled',
  'data-disabled:hover:border-components-checkbox-border-disabled data-disabled:hover:bg-components-checkbox-bg-disabled',
  'data-disabled:data-checked:border-transparent data-disabled:data-checked:bg-components-checkbox-bg-disabled-checked data-disabled:data-checked:text-components-checkbox-icon-disabled',
  'data-disabled:data-checked:hover:bg-components-checkbox-bg-disabled-checked',
  'data-disabled:data-indeterminate:border-transparent data-disabled:data-indeterminate:bg-components-checkbox-bg-disabled-checked data-disabled:data-indeterminate:text-components-checkbox-icon-disabled',
  'data-disabled:data-indeterminate:hover:bg-components-checkbox-bg-disabled-checked',
)

const checkboxIndicatorClassName =
  'flex size-3 items-center justify-center text-current data-unchecked:hidden'

const checkboxSkeletonClassName = 'size-4 shrink-0 rounded-sm bg-text-quaternary opacity-20'

type CheckboxProps = Omit<BaseCheckbox.Root.Props, 'children'>
type CheckboxChangeEventReason = BaseCheckbox.Root.ChangeEventReason
type CheckboxChangeEventDetails = BaseCheckbox.Root.ChangeEventDetails

/**
 * A checkbox control supporting checked, unchecked, and indeterminate states.
 * Renders a `<span>` element and a hidden `<input>` beside.
 *
 * Pair with a visible `FieldLabel` or `<label>`; use `aria-label` only when no visible label
 * exists.
 *
 * Upstream: [Base UI Checkbox](https://base-ui.com/react/components/checkbox)
 */
function Checkbox({ className, ...props }: CheckboxProps) {
  return (
    <BaseCheckbox.Root
      className={(state) => cn(checkboxRootClassName, resolveClassName(className, state))}
      {...props}
    >
      <BaseCheckbox.Indicator
        className={checkboxIndicatorClassName}
        render={(indicatorProps, state) => (
          <span {...indicatorProps}>
            {state.indeterminate ? (
              <span className="block h-[1.5px] w-1.75 rounded-full bg-current" />
            ) : (
              <span className="i-dify-ui-ri-check-line block size-3 shrink-0" />
            )}
          </span>
        )}
      />
    </BaseCheckbox.Root>
  )
}

type CheckboxSkeletonProps = React.ComponentProps<'div'>

/**
 * A loading placeholder in the shape of a checkbox.
 * Renders a `<div>` element.
 */
function CheckboxSkeleton({ className, ...props }: CheckboxSkeletonProps) {
  return <div className={cn(checkboxSkeletonClassName, className)} {...props} />
}

export { Checkbox, CheckboxSkeleton }

export type {
  CheckboxChangeEventDetails,
  CheckboxChangeEventReason,
  CheckboxProps,
  CheckboxSkeletonProps,
}
