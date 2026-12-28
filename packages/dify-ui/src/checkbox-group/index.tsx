'use client'

import { CheckboxGroup as BaseCheckboxGroup } from '@base-ui/react/checkbox-group'

type CheckboxGroupProps = BaseCheckboxGroup.Props
type CheckboxGroupChangeEventReason = BaseCheckboxGroup.ChangeEventReason
type CheckboxGroupChangeEventDetails = BaseCheckboxGroup.ChangeEventDetails
/**
 * Provides shared state to a series of checkboxes, including `allValues` and parent checkbox
 * coordination.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Checkbox Group](https://base-ui.com/react/components/checkbox-group)
 */
const CheckboxGroup = BaseCheckboxGroup

export { CheckboxGroup }

export type { CheckboxGroupChangeEventDetails, CheckboxGroupChangeEventReason, CheckboxGroupProps }
