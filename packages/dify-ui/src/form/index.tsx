'use client'

import { Form as BaseForm } from '@base-ui/react/form'

/**
 * A native form element with consolidated client and server error handling.
 * Renders a `<form>` element.
 *
 * Upstream: [Base UI Form](https://base-ui.com/react/components/form)
 */
const Form = BaseForm

type FormActions = BaseForm.Actions
type FormSubmitEventReason = BaseForm.SubmitEventReason
type FormSubmitEventDetails = BaseForm.SubmitEventDetails

type FormProps<FormValues extends BaseForm.Values = BaseForm.Values> = BaseForm.Props<FormValues>

export { Form }
export type { FormActions, FormProps, FormSubmitEventDetails, FormSubmitEventReason }
