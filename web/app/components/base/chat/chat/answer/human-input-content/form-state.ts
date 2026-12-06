import type {
  HumanInputFilledFormData,
  HumanInputFormData,
  HumanInputFormTimeoutData,
} from '@/types/workflow'
import { enrichSubmittedHumanInputFormData } from './submitted-utils'

type HumanInputFormState = {
  humanInputFormDataList?: HumanInputFormData[]
  humanInputFilledFormDataList?: HumanInputFilledFormData[]
}

// The chat memoizes answers by comparing their fields, so each update replaces the lists it changes
// instead of changing them in place.

export const updatePendingHumanInputForm = (
  state: HumanInputFormState,
  data: HumanInputFormData,
) => {
  const forms = state.humanInputFormDataList ?? []
  state.humanInputFormDataList = forms.some((form) => form.form_id === data.form_id)
    ? forms.map((form) => (form.form_id === data.form_id ? data : form))
    : [...forms, data]
}

export const updateFilledHumanInputForm = (
  state: HumanInputFormState,
  data: HumanInputFilledFormData,
) => {
  const pendingForms = state.humanInputFormDataList
  const pendingForm = pendingForms?.find((form) => form.form_id === data.form_id)
  if (pendingForms && pendingForm)
    state.humanInputFormDataList = pendingForms.filter((form) => form !== pendingForm)
  const filledForm = enrichSubmittedHumanInputFormData(data, pendingForm)
  const filledForms = state.humanInputFilledFormDataList ?? []
  state.humanInputFilledFormDataList = filledForms.some((form) => form.form_id === data.form_id)
    ? filledForms.map((form) => (form.form_id === data.form_id ? { ...form, ...filledForm } : form))
    : [...filledForms, filledForm]
}

export const updateHumanInputFormTimeout = (
  state: HumanInputFormState,
  data: HumanInputFormTimeoutData,
) => {
  const forms = state.humanInputFormDataList
  if (!forms?.some((form) => form.form_id === data.form_id)) return
  state.humanInputFormDataList = forms.map((form) =>
    form.form_id === data.form_id ? { ...form, expiration_time: data.expiration_time } : form,
  )
}
