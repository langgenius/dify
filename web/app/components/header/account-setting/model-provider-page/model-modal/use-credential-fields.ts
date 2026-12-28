import type { CredentialDialogPayload } from './handle'
import type { FormSchema } from '@/app/components/base/form/types'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { genModelNameFormSchema, genModelTypeFormSchema } from '../utils'

const formFieldTypes = new Set<string>(Object.values(FormTypeEnum))

/** Providers can declare types the form has no field for, such as `switch`. */
const hasFormField = <T extends { type: string }>(
  schema: T,
): schema is T & { type: FormTypeEnum } => formFieldTypes.has(schema.type)

/** The fields and initial values of a credential form, shared by the form and its skeleton. */
export function useCredentialFields(
  payload: CredentialDialogPayload,
  savedCredentials?: Record<string, unknown> | null,
) {
  const { t } = useTranslation(['modelProvider', 'plugin'])
  const { type, provider } = payload
  const credential = 'credential' in payload ? payload.credential : undefined
  const model = 'model' in payload ? payload.model : undefined
  const providerSchema =
    type === 'provider-credential'
      ? provider.provider_credential_schema
      : provider.model_credential_schema
  const credentialSchemas = providerSchema?.credential_form_schemas ?? []
  const isOfficialOpenAIProvider =
    provider.provider === ModelProviderQuotaGetPaid.OPENAI || provider.provider === 'openai'

  const schemas = [
    ...(type === 'new-model'
      ? [
          genModelNameFormSchema(provider.model_credential_schema?.model),
          genModelTypeFormSchema(provider.supported_model_types),
        ]
      : []),
    {
      type: FormTypeEnum.textInput,
      variable: '__authorization_name__',
      label: t(($) => $['auth.authorizationName'], { ns: 'plugin' }),
      required: false,
    },
    ...credentialSchemas,
  ]
  const formSchemas = schemas.filter(hasFormField).map((schema): FormSchema => ({
    ...schema,
    name: schema.variable,
    showRadioUI: schema.type === FormTypeEnum.radio,
    ...(isOfficialOpenAIProvider &&
      schema.variable === 'api_protocol' && {
        description: t(($) => $['modelProvider.auth.openAIResponsesAPITip'], {
          ns: 'modelProvider',
        }),
      }),
  }))

  const defaultValues: Record<string, unknown> = {
    ...Object.fromEntries(credentialSchemas.map((schema) => [schema.variable, schema.default])),
    ...(credential && { __authorization_name__: credential.credential_name, ...savedCredentials }),
    // Fields can depend on the model type through `show_on`, here and in the backend's validation.
    ...(model && { __model_name: model.model, __model_type: model.model_type }),
  }

  return { formSchemas, defaultValues }
}
