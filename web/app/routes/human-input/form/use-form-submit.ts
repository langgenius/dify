import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { submitHumanInputFormMutationOptions } from '@/service/share-queries'

export const useFormSubmit = (token: string) => {
  const [success, setSuccess] = useState(false)
  const { mutate: submitForm, isPending: isSubmitting } = useMutation(
    submitHumanInputFormMutationOptions(),
  )

  const submit = (inputs: Record<string, unknown> | undefined, actionID: string) => {
    submitForm(
      {
        token,
        data: {
          inputs: inputs || {},
          action: actionID,
        },
      },
      {
        onSuccess: () => {
          setSuccess(true)
        },
      },
    )
  }

  return {
    isSubmitting,
    submit,
    success,
  }
}
