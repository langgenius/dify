// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { createProviderResponseFixture } from '@/test/console/model-provider'
import { FormTypeEnum, ModelTypeEnum } from '../declarations'
import { modelProviderDetailsQueryOptions } from '../query-options'

describe('modelProviderDetailsQueryOptions', () => {
  it('should map credential schemas and nullable provider fields to the UI provider', () => {
    const select = modelProviderDetailsQueryOptions().select
    const { data } = select({
      data: [
        createProviderResponseFixture({
          help: null,
          background: null,
          provider_credential_schema: {
            credential_form_schemas: [
              {
                variable: 'api_key',
                type: 'secret-input',
                label: { en_US: 'API Key', zh_Hans: null },
                max_length: 0,
                required: false,
                show_on: [],
                options: [{ label: { en_US: 'One' }, value: '1', show_on: [] }],
              },
            ],
          },
          system_configuration: {
            enabled: true,
            current_quota_type: null,
            quota_configurations: [],
          },
        }),
      ],
    })

    expect(data[0]).toMatchObject({
      label: { en_US: 'OpenAI', zh_Hans: 'OpenAI' },
      help: undefined,
      background: undefined,
      supported_model_types: [ModelTypeEnum.textGeneration],
      system_configuration: { enabled: true, quota_configurations: [] },
      provider_credential_schema: {
        credential_form_schemas: [
          {
            name: 'api_key',
            variable: 'api_key',
            type: FormTypeEnum.secretInput,
            label: { en_US: 'API Key', zh_Hans: 'API Key' },
            required: false,
            show_on: [],
            options: [{ label: { en_US: 'One', zh_Hans: 'One' }, value: '1', show_on: [] }],
          },
        ],
      },
    })
    expect(data[0]!.system_configuration.current_quota_type).toBeUndefined()
  })
})
