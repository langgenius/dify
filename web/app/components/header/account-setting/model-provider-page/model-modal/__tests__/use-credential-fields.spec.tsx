import type {
  Credential,
  CredentialFormSchema,
  CustomModelCredential,
  ModelProvider,
} from '../../declarations'
import { renderHook } from '@testing-library/react'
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

const names = (fields: ReturnType<typeof useCredentialFields>) =>
  fields.formSchemas.map((schema) => schema.name)

it('uses the provider schema and its defaults for a provider credential', () => {
  const { result } = renderHook(() =>
    useCredentialFields({ type: 'provider-credential', provider }),
  )
  expect(names(result.current)).toEqual(['__authorization_name__', 'api_key'])
  expect(result.current.defaultValues).toEqual({ api_key: 'default-value' })
})

it('asks for the model before its credential when adding a new model', () => {
  const { result } = renderHook(() => useCredentialFields({ type: 'new-model', provider }))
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
      { type: 'model-credential', provider, credential, model },
      { model_key: 'saved-key' },
    ),
  )
  expect(names(result.current)).toEqual(['__authorization_name__', 'model_key'])
  expect(result.current.defaultValues).toEqual({
    model_key: 'saved-key',
    __authorization_name__: 'Production',
    __model_name: 'gpt-4',
    __model_type: 'llm',
  })
})

it('leaves out declared types that have no form field', () => {
  const { result } = renderHook(() =>
    useCredentialFields({
      type: 'provider-credential',
      provider: {
        ...provider,
        provider_credential_schema: {
          credential_form_schemas: [field('api_key'), { ...field('stream'), type: 'switch' }],
        },
      },
    }),
  )
  expect(names(result.current)).toEqual(['__authorization_name__', 'api_key'])
})
