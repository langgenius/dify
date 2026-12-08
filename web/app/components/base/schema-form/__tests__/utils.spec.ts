import type { FormSchema } from '../types'
import { FormTypeEnum } from '../types'
import {
  areRequiredSchemaFieldsFilled,
  getInitialSchemaValues,
  hasSchemaValue,
  HIDDEN_SECRET_VALUE,
  isSchemaFieldVisible,
  maskPristineSecretValues,
} from '../utils'

const schemas: FormSchema[] = [
  { name: 'mode', label: 'Mode', type: FormTypeEnum.radio, required: true, default: 'custom' },
  {
    name: 'api_key',
    label: 'API Key',
    type: FormTypeEnum.secretInput,
    required: true,
    show_on: [{ variable: 'mode', value: 'custom' }],
  },
  { name: 'retries', label: 'Retries', type: FormTypeEnum.textNumber, required: true, default: 0 },
  { name: 'enabled', label: 'Enabled', type: FormTypeEnum.boolean, required: true, default: false },
]

describe('schema-form utils', () => {
  it('initializes schema defaults including false and 0 and applies defined overrides', () => {
    expect(
      getInitialSchemaValues(schemas, {
        api_key: 'existing-secret',
        retries: undefined,
        __credential_id__: 'cred-1',
      }),
    ).toEqual({
      mode: 'custom',
      api_key: 'existing-secret',
      retries: 0,
      enabled: false,
      __credential_id__: 'cred-1',
    })
  })

  it('evaluates show_on visibility conditions', () => {
    expect(isSchemaFieldVisible(schemas[1]!, { mode: 'custom' })).toBe(true)
    expect(isSchemaFieldVisible(schemas[1]!, { mode: 'default' })).toBe(false)
    expect(isSchemaFieldVisible(schemas[0]!, {})).toBe(true)
  })

  it('checks required values while preserving 0 and false and optionally trimming strings', () => {
    expect(hasSchemaValue(0)).toBe(true)
    expect(hasSchemaValue(false)).toBe(true)
    expect(hasSchemaValue('')).toBe(false)
    expect(hasSchemaValue([])).toBe(false)
    expect(hasSchemaValue(['a'])).toBe(true)
    expect(hasSchemaValue('   ')).toBe(true)
    expect(hasSchemaValue('   ', { trimStrings: true })).toBe(false)
  })

  it('checks completeness only for visible required fields', () => {
    expect(
      areRequiredSchemaFieldsFilled(schemas, { mode: 'default', retries: 0, enabled: false }),
    ).toBe(true)
    expect(
      areRequiredSchemaFieldsFilled(
        schemas,
        {
          mode: 'custom',
          api_key: '   ',
          retries: 0,
          enabled: false,
        },
        { trimStrings: true },
      ),
    ).toBe(false)
    expect(
      areRequiredSchemaFieldsFilled(
        schemas,
        {
          mode: 'custom',
          api_key: 'sk-123',
          retries: 0,
          enabled: false,
        },
        { trimStrings: true },
      ),
    ).toBe(true)
  })

  it('masks untouched non-empty secret fields while preserving edited and non-secret values', () => {
    const masked = maskPristineSecretValues(
      [
        { name: 'api_key', label: 'API Key', type: FormTypeEnum.secretInput, required: true },
        { name: 'other_secret', label: 'Other', type: FormTypeEnum.secretInput, required: false },
        { name: 'empty_secret', label: 'Empty', type: FormTypeEnum.secretInput, required: false },
        { name: 'name', label: 'Name', type: FormTypeEnum.textInput, required: false },
      ],
      {
        api_key: 'unchanged-masked-value',
        other_secret: 'new-secret',
        empty_secret: '',
        name: 'My Key',
      },
      new Set(['other_secret']),
    )

    expect(masked).toEqual({
      api_key: HIDDEN_SECRET_VALUE,
      other_secret: 'new-secret',
      empty_secret: '',
      name: 'My Key',
    })
  })
})
