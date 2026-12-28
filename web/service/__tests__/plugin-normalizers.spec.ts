// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { supportedLocales } from '@/i18n/locale'
import {
  getBoolean,
  getNumber,
  getObjectString,
  getRecord,
  getRecordArray,
  getString,
  getStringArray,
  isRecord,
  normalizeI18nObject,
  normalizeParameterOptions,
  normalizeTriggerCredentialSchema,
  normalizeTriggerEvent,
  normalizeTriggerParameterSchema,
} from '@/service/plugin-normalizers'

describe('plugin normalizer primitives', () => {
  it('distinguishes plain objects from arrays and primitives', () => {
    expect(isRecord({ a: 1 })).toBe(true)
    expect(isRecord(null)).toBe(false)
    expect(isRecord(undefined)).toBe(false)
    expect(isRecord([])).toBe(false)
    expect(isRecord('text')).toBe(false)
  })

  it('extracts primitive values and ignores prototype keys', () => {
    expect(getString('hello')).toBe('hello')
    expect(getString(123)).toBe('')
    expect(getBoolean(true)).toBe(true)
    expect(getBoolean('true')).toBe(false)
    expect(getNumber(0)).toBe(0)
    expect(getNumber('0')).toBeUndefined()

    const obj = { host: 'example.com', count: 42 }
    expect(getObjectString(obj, 'host')).toBe('example.com')
    expect(getObjectString(obj, 'count')).toBe('')
    expect(getObjectString(obj, 'toString')).toBe('')
    expect(getObjectString(['example.com'], '0')).toBe('')
  })

  it('extracts nested records, record arrays, and string arrays safely', () => {
    const source = {
      nested: { ok: true },
      invalidNested: ['not-a-record'],
      items: [{ id: '1' }, null, 'bad', ['array'], { id: '2' }],
    }

    expect(getRecord(source, 'nested')).toEqual({ ok: true })
    expect(getRecord(source, 'invalidNested')).toBeUndefined()
    expect(getRecord(source, 'constructor')).toBeUndefined()
    expect(getRecordArray(source, 'items')).toEqual([{ id: '1' }, { id: '2' }])
    expect(getRecordArray(null, 'items')).toEqual([])
    expect(getStringArray(['a', 1, null, 'b'])).toEqual(['a', 'b'])
    expect(getStringArray('not-an-array')).toEqual([])
  })
})

describe('normalizeI18nObject', () => {
  it('supports snake_case and BCP-47 keys and populates every supported locale', () => {
    const result = normalizeI18nObject({
      en_US: 'English',
      'zh-Hans': '简体中文',
      ja_JP: '日本語',
      'pt-BR': 'Português',
      fr_FR: 'Français',
    })

    expect(result.en_US).toBe('English')
    expect(result['en-US']).toBe('English')
    expect(result.zh_Hans).toBe('简体中文')
    expect(result['zh-Hans']).toBe('简体中文')
    expect(result.ja_JP).toBe('日本語')
    expect(result['ja-JP']).toBe('日本語')
    expect(result.pt_BR).toBe('Português')
    expect(result['pt-BR']).toBe('Português')
    expect(result.fr_FR).toBe('Français')
    expect(result['fr-FR']).toBe('Français')
    expect(result['de-DE']).toBe('English')

    for (const locale of supportedLocales) expect(typeof result[locale]).toBe('string')
  })

  it('falls back to BCP-47 en-US and then the explicit fallback for nullish or non-object input', () => {
    expect(normalizeI18nObject({ 'en-US': 'Fallback EN' }, 'Default')).toMatchObject({
      'en-US': 'Fallback EN',
      en_US: 'Fallback EN',
      'zh-Hans': 'Fallback EN',
    })
    expect(normalizeI18nObject(undefined, 'Parameter Name')).toMatchObject({
      'en-US': 'Parameter Name',
      en_US: 'Parameter Name',
      zh_Hans: 'Parameter Name',
      ja_JP: 'Parameter Name',
      pt_BR: 'Parameter Name',
      fr_FR: 'Parameter Name',
    })
    expect(normalizeI18nObject(['ignored'], 'Array Fallback')['en-US']).toBe('Array Fallback')
  })
})

describe('normalizeParameterOptions', () => {
  it('controls label fallback and icon inclusion independently', () => {
    const raw = [
      { value: 'oauth', label: { en_US: '' }, icon: 'oauth.svg' },
      { value: 'token', label: { en_US: 'Token' }, icon: '' },
      'invalid',
    ]

    expect(
      normalizeParameterOptions(raw, { fallbackLabelToValue: true, includeIcon: true }),
    ).toEqual([
      {
        value: 'oauth',
        label: expect.objectContaining({ en_US: 'oauth', 'en-US': 'oauth' }),
        icon: 'oauth.svg',
      },
      {
        value: 'token',
        label: expect.objectContaining({ en_US: 'Token', 'en-US': 'Token' }),
        icon: undefined,
      },
    ])

    const withoutFallbackOrIcon = normalizeParameterOptions(raw, {
      fallbackLabelToValue: false,
      includeIcon: false,
    })
    expect(withoutFallbackOrIcon[0]).not.toHaveProperty('icon')
    expect(withoutFallbackOrIcon[0]?.label.en_US).toBe('')
  })
})

describe('normalizeTriggerParameterSchema and normalizeTriggerCredentialSchema', () => {
  it('normalizes form types and parameter defaults consistently', () => {
    const numberParam = normalizeTriggerParameterSchema({
      name: 'retries',
      type: 'number',
      default: 0,
      required: true,
    })
    expect(numberParam.type).toBe(FormTypeEnum.textNumber)
    expect(numberParam.default).toBe('0')
    expect(numberParam.required).toBe(true)
    expect(numberParam.label.en_US).toBe('retries')

    const arrayParam = normalizeTriggerParameterSchema({
      name: 'tags',
      type: 'array',
      default: ['a', 1, 'b'],
      multiple: true,
    })
    expect(arrayParam.type).toBe(FormTypeEnum.textInput)
    expect(arrayParam.default).toEqual(['a', 'b'])
    expect(arrayParam.multiple).toBe(true)

    const unknownParam = normalizeTriggerParameterSchema({
      name: 'custom',
      type: 'unknown-type',
      default: null,
    })
    expect(unknownParam.type).toBe(FormTypeEnum.textInput)
    expect(unknownParam.default).toBeUndefined()
  })

  it('normalizes credential schema metadata and omits icons when configured', () => {
    const schema = normalizeTriggerCredentialSchema(
      {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        url: 'https://example.com/docs',
        help: { en_US: 'Create a key' },
        placeholder: { en_US: 'sk-...' },
        options: [{ value: 'prod', label: { en_US: 'Prod' }, icon: 'prod.svg' }],
      },
      { includeIcon: false },
    )

    expect(schema.name).toBe('api_key')
    expect(schema.type).toBe(FormTypeEnum.secretInput)
    expect(schema.required).toBe(true)
    expect(schema.url).toBe('https://example.com/docs')
    expect(schema.help.en_US).toBe('Create a key')
    expect(schema.placeholder.en_US).toBe('sk-...')
    expect(schema.options).toHaveLength(1)
    expect(schema.options[0]).not.toHaveProperty('icon')
  })
})

describe('normalizeTriggerEvent', () => {
  it('normalizes event identity, optional provider, parameter bounds, and output schema', () => {
    const event = normalizeTriggerEvent(
      {
        name: 'issue_opened',
        identity: {
          author: 'Dify',
          name: '',
          provider: '',
        },
        parameters: [
          {
            name: 'count',
            type: 'number',
            default: 0,
            min: 1,
            max: 'invalid',
            precision: null,
          },
        ],
      },
      { fallbackLabelToValue: true },
    )

    expect(event.identity.name).toBe('issue_opened')
    expect(event.identity.label.en_US).toBe('issue_opened')
    expect(event.identity.provider).toBeUndefined()
    expect(event.description.en_US).toBe('issue_opened')
    expect(event.output_schema).toEqual({})
    expect(event.parameters[0]?.default).toBe(0)
    expect(event.parameters[0]?.min).toBe(1)
    expect(event.parameters[0]?.max).toBeUndefined()
    expect(event.parameters[0]?.precision).toBeUndefined()
  })
})
