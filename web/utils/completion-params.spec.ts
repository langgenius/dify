import type {
  FormValue,
  ModelParameterRule,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { mergeValidCompletionParams } from './completion-params'

const createRule = (overrides: Partial<ModelParameterRule> = {}): ModelParameterRule => ({
  name: 'value',
  type: 'int',
  label: { en_US: 'Value', zh_Hans: '值' },
  required: false,
  ...overrides,
})

describe('mergeValidCompletionParams', () => {
  it.each([undefined, {}])('accepts an empty parameter set: %j', (params) => {
    expect(mergeValidCompletionParams(params, [])).toEqual({ params: {}, removedDetails: {} })
  })

  it.each([
    { type: 'int', value: 0, min: 0, max: 2 },
    { type: 'int', value: 2, min: 0, max: 2 },
    { type: 'int', value: 999999 },
    { type: 'float', value: 0.7, min: 0, max: 2 },
    { type: 'boolean', value: false },
    { type: 'boolean', value: true },
    { type: 'string', value: '' },
    { type: 'text', value: 'Hello world' },
    { type: 'string', value: 'gpt-4', options: ['gpt-4'] },
    { type: 'text', value: 'unrestricted', options: [] },
  ])('preserves $type value $value', ({ value, ...rule }) => {
    expect(mergeValidCompletionParams({ value }, [createRule(rule)])).toEqual({
      params: { value },
      removedDetails: {},
    })
  })

  it.each([
    { type: 'int', value: '100' },
    { type: 'int', value: 1.5 },
    { type: 'int', value: Number.NaN },
    { type: 'float', value: Number.NaN },
    { type: 'float', value: Number.POSITIVE_INFINITY },
    { type: 'float', value: Number.NEGATIVE_INFINITY },
    { type: 'boolean', value: 'yes' },
    { type: 'string', value: 1 },
    { type: 'text', value: ['text'] },
  ])('rejects invalid $type value $value even without range constraints', ({ type, value }) => {
    expect(mergeValidCompletionParams({ value }, [createRule({ type })])).toEqual({
      params: {},
      removedDetails: { value: 'invalid type' },
    })
  })

  it.each([-1, 3])('reports the allowed range for %s', (value) => {
    expect(mergeValidCompletionParams({ value }, [createRule({ min: 0, max: 2 })])).toEqual({
      params: {},
      removedDetails: { value: 'out of range (0-2)' },
    })
  })

  it.each(['string', 'text'])('rejects an unavailable %s option', (type) => {
    expect(
      mergeValidCompletionParams({ value: 'invalid' }, [createRule({ type, options: ['gpt-4'] })]),
    ).toEqual({
      params: {},
      removedDetails: { value: 'unsupported option' },
    })
  })

  it.each([true, false])('keeps unlisted stop sequences only in advanced mode (%s)', (advanced) => {
    expect(mergeValidCompletionParams({ stop: ['END'] }, [], advanced)).toEqual(
      advanced
        ? { params: { stop: ['END'] }, removedDetails: {} }
        : { params: {}, removedDetails: { stop: 'unsupported' } },
    )
  })

  it('keeps valid parameters while explaining each discarded parameter', () => {
    const params: FormValue = {
      temperature: 0.7,
      max_tokens: 5000,
      model: 'gpt-4',
      unsupported: 'value',
    }
    const rules = [
      createRule({ name: 'temperature', type: 'float', min: 0, max: 2 }),
      createRule({ name: 'max_tokens', min: 1, max: 4096 }),
      createRule({ name: 'model', type: 'string', options: ['gpt-4'] }),
    ]
    expect(mergeValidCompletionParams(params, rules)).toEqual({
      params: { temperature: 0.7, model: 'gpt-4' },
      removedDetails: { max_tokens: 'out of range (1-4096)', unsupported: 'unsupported' },
    })
  })

  it('rejects a parameter with an unsupported rule type', () => {
    expect(
      mergeValidCompletionParams({ value: 'custom' }, [createRule({ type: 'unknown_type' })]),
    ).toEqual({
      params: {},
      removedDetails: { value: 'unsupported rule type: unknown_type' },
    })
  })

  describe('with oldRules (model switch context)', () => {
    it('silently drops parameters that were in neither old nor new model rules', () => {
      // Simulates the default temperature: 0.7 that ships with a new LLM node
      // when switching between two models that do not expose temperature.
      const params: FormValue = { temperature: 0.7 }
      const newRules: ModelParameterRule[] = []
      const oldRules: ModelParameterRule[] = []
      expect(mergeValidCompletionParams(params, newRules, false, oldRules)).toEqual({
        params: {},
        removedDetails: {},
      })
    })

    it('warns about parameters that were in old rules but not new rules', () => {
      const params: FormValue = { temperature: 0.7 }
      const newRules: ModelParameterRule[] = []
      const oldRules: ModelParameterRule[] = [
        createRule({ name: 'temperature', type: 'float', min: 0, max: 2 }),
      ]
      expect(mergeValidCompletionParams(params, newRules, false, oldRules)).toEqual({
        params: {},
        removedDetails: { temperature: 'unsupported' },
      })
    })

    it('preserves parameters that are in new rules regardless of old rules', () => {
      const params: FormValue = { temperature: 0.7 }
      const newRules: ModelParameterRule[] = [
        createRule({ name: 'temperature', type: 'float', min: 0, max: 2 }),
      ]
      const oldRules: ModelParameterRule[] = []
      expect(mergeValidCompletionParams(params, newRules, false, oldRules)).toEqual({
        params: { temperature: 0.7 },
        removedDetails: {},
      })
    })

    it('mixes silently-dropped and warned parameters correctly', () => {
      const params: FormValue = { temperature: 0.7, max_tokens: 5000 }
      const newRules: ModelParameterRule[] = []
      const oldRules: ModelParameterRule[] = [
        createRule({ name: 'max_tokens', type: 'int', min: 1, max: 4096 }),
      ]
      // temperature was not in old rules -> silently dropped
      // max_tokens was in old rules but not new -> warned
      expect(mergeValidCompletionParams(params, newRules, false, oldRules)).toEqual({
        params: {},
        removedDetails: { max_tokens: 'unsupported' },
      })
    })

    it('falls back to warning when oldRules is omitted (backward compat)', () => {
      const params: FormValue = { temperature: 0.7 }
      const newRules: ModelParameterRule[] = []
      expect(mergeValidCompletionParams(params, newRules, false)).toEqual({
        params: {},
        removedDetails: { temperature: 'unsupported' },
      })
    })
  })
})
