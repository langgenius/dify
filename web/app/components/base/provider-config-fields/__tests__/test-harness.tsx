import type { FormProps } from '@langgenius/dify-ui/form'
import type {
  CredentialSecretPayload,
  ProviderConfigValue,
  ProviderConfigValues,
  ProviderSecretStates,
  RenderableProviderConfig,
} from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { Form } from '@langgenius/dify-ui/form'
import { useState } from 'react'
import { ProviderConfigFields } from '../provider-config-fields'
import { buildCredentialSecretPayload, extractProviderConfigValues } from '../utils'

export type HarnessProps = {
  configs: readonly RenderableProviderConfig[]
  defaultValues?: Readonly<Record<string, unknown>>
  secrets?: ProviderSecretStates
  onFieldChange?: (name: string, value: ProviderConfigValue | undefined) => void
  disabled?: boolean
  validationMode?: FormProps['validationMode']
  initialErrors?: Record<string, string | string[]>
  onSubmit?: (values: ProviderConfigValues) => void
  onSubmitSecretPayload?: (payload: CredentialSecretPayload) => void
}

export function ProviderConfigFormHarness({
  configs,
  defaultValues,
  secrets,
  onFieldChange,
  disabled = false,
  validationMode,
  initialErrors,
  onSubmit,
  onSubmitSecretPayload,
}: HarnessProps) {
  const [errors] = useState<Record<string, string | string[]>>(() => initialErrors ?? {})

  return (
    <Form
      errors={errors}
      validationMode={validationMode}
      onFormSubmit={(formValues) => {
        onSubmit?.(extractProviderConfigValues(configs, formValues))
        onSubmitSecretPayload?.(buildCredentialSecretPayload(configs, formValues))
      }}
    >
      <ProviderConfigFields
        configs={configs}
        defaultValues={defaultValues}
        secrets={secrets}
        onFieldChange={onFieldChange}
        disabled={disabled}
      />
      <Button type="submit">Save</Button>
    </Form>
  )
}
