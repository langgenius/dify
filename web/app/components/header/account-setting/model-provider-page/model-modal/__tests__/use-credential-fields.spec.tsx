import type {
  Credential,
  CredentialFormSchema,
  CustomModelCredential,
  ModelProvider,
} from '../../declarations'
import { renderHook } from '@testing-library/react'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../../declarations'
import { useCredentialFields } from '../use-credential-fields'

const field = (variable: string): CredentialFormSchema => ({
  name: variable,
  variable,
  type: 'text-input',
  label: { en_US: variable, zh_Hans: variable },
  required: true,
  show_on: [],
  default: 'default-value',
})
const provider: ModelProvider = {
  provider: 'openai',
  label: { en_US: 'OpenAI', zh_Hans: 'OpenAI' },
  provider_credential_schema: { credential_form_schemas: [field('api_key')] },
  model_credential_schema: {
    model: {
      label: { en_US: 'Model', zh_Hans: 'Model' },
      placeholder: { en_US: 'Model', zh_Hans: 'Model' },
    },
    credential_form_schemas: [field('model_key')],
  },
  supported_model_types: ['llm'],
  configurate_methods: ['predefined-model', 'customizable-model'],
  preferred_provider_type: 'custom',
  custom_configuration: { status: 'active' },
  system_configuration: { enabled: false, quota_configurations: [] },
}
const credential: Credential = { credential_id: 'credential-1', credential_name: 'Production' }
const model: CustomModelCredential = { model: 'gpt-4', model_type: 'llm' }

const { predefinedModel, customizableModel } = ConfigurationMethodEnum
const names = (fields: ReturnType<typeof useCredentialFields>) =>
  fields.formSchemas.map((schema) => schema.name)

it.each([
  { configurateMethod: predefinedModel, variable: 'api_key' },
  { configurateMethod: customizableModel, variable: 'model_key' },
])('uses the $configurateMethod schema and its defaults', ({ configurateMethod, variable }) => {
  const { result } = renderHook(() => useCredentialFields({ provider, configurateMethod }))
  expect(names(result.current)).toEqual(['__authorization_name__', variable])
  expect(result.current.defaultValues).toEqual({ [variable]: 'default-value' })
})

it('asks for the model before its credential when adding a custom model', () => {
  const { result } = renderHook(() =>
    useCredentialFields({
      provider,
      configurateMethod: customizableModel,
      mode: ModelModalModeEnum.configCustomModel,
    }),
  )
  expect(names(result.current)).toEqual([
    '__model_name',
    '__model_type',
    '__authorization_name__',
    'model_key',
  ])
})

it('prefills saved credentials over defaults and retains custom model identity', () => {
  const { result } = renderHook(() =>
    useCredentialFields(
      { provider, configurateMethod: customizableModel, credential, model },
      { model_key: 'saved-key' },
    ),
  )
  expect(result.current.defaultValues).toEqual({
    model_key: 'saved-key',
    __authorization_name__: 'Production',
    __model_name: 'gpt-4',
    __model_type: 'llm',
  })
})
