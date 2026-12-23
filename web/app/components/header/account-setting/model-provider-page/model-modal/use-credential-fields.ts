import type { CredentialDialogPayload } from './handle'
import type { FormSchema } from '@/app/components/base/form/types'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'
import { genModelNameFormSchema, genModelTypeFormSchema } from '../utils'

type CredentialFieldsInput = Pick<
  CredentialDialogPayload,
  'provider' | 'configurateMethod' | 'mode' | 'model' | 'credential'
>

/** The fields and initial values of a credential form, shared by the form and its skeleton. */
export function useCredentialFields(
  { provider, configurateMethod, mode, model, credential }: CredentialFieldsInput,
  savedCredentials?: Record<string, unknown> | null,
) {
  const { t } = useTranslation(['modelProvider', 'plugin'])
  const providerSchema =
    configurateMethod === ConfigurationMethodEnum.predefinedModel
      ? provider.provider_credential_schema
      : provider.model_credential_schema
  const credentialSchemas = providerSchema?.credential_form_schemas ?? []
  const isOfficialOpenAIProvider =
    provider.provider === ModelProviderQuotaGetPaid.OPENAI || provider.provider === 'openai'

  const formSchemas = [
    ...(mode === ModelModalModeEnum.configCustomModel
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
  ].map((schema) => ({
    ...schema,
    name: schema.variable,
    showRadioUI: schema.type === FormTypeEnum.radio,
    ...(isOfficialOpenAIProvider &&
      schema.variable === 'api_protocol' && {
        description: t(($) => $['modelProvider.auth.openAIResponsesAPITip'], {
          ns: 'modelProvider',
        }),
      }),
  })) as FormSchema[]

  const defaultValues: Record<string, unknown> = {
    ...Object.fromEntries(credentialSchemas.map((schema) => [schema.variable, schema.default])),
    ...(credential && { __authorization_name__: credential.credential_name, ...savedCredentials }),
    ...(model && { __model_name: model.model, __model_type: model.model_type }),
  }

  return { formSchemas, defaultValues }
}
