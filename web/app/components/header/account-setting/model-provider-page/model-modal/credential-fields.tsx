import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { useCredentialFields } from './use-credential-fields'
import type { FormRefObject } from '@/app/components/base/form/types'
import { useRef } from 'react'
import AuthForm from '@/app/components/base/form/form-scenarios/auth'

type CredentialFieldsProps = ReturnType<typeof useCredentialFields> & {
  id: string
  savedCredentials?: Record<string, unknown> | null
  onSubmit: (credential: ParserCredentialCreate) => void
}

/** The credential form. `onSubmit` receives a request body once every visible field is valid. */
export function CredentialFields({
  savedCredentials,
  onSubmit,
  ...formProps
}: CredentialFieldsProps) {
  const formRef = useRef<FormRefObject>(null)

  return (
    <AuthForm
      {...formProps}
      ref={formRef}
      savedValues={savedCredentials}
      inputClassName="justify-start"
      preventDefaultSubmit
      onSubmit={() => {
        const result = formRef.current?.getFormValues({
          needCheckValidatedValues: true,
        })
        if (!result?.isCheckValidated) return

        const { __authorization_name__: name, ...credentials } = result.values
        onSubmit({ name, credentials })
      }}
    />
  )
}
