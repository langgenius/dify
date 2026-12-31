import type { ToolFormSchema } from '../to-form-schema'
import { describe, expect, it } from 'vitest'
import { applyToolConfigChange } from '../reset-on-change'

const applyParameterChange = ({
  schemas,
  previousValue,
  nextValue,
}: {
  schemas: (Pick<ToolFormSchema, 'variable'> & Partial<ToolFormSchema>)[]
  previousValue: Record<string, unknown>
  nextValue: Record<string, unknown>
}) =>
  applyToolConfigChange(
    schemas.map((schema) => ({
      name: schema.variable,
      type: 'text-input',
      _type: 'string',
      required: false,
      label: { en_US: schema.variable, zh_Hans: schema.variable },
      form: 'llm',
      show_on: [],
      reset_on_change: [],
      ...schema,
    })),
    { settings: {}, parameters: previousValue },
    { parameters: nextValue },
    { isVisible: () => true, reset: (schema) => schema.default ?? null },
  ).parameters

describe('applyToolConfigChange', () => {
  it('should reset watched dependents in the same value update', () => {
    const nextValue = applyParameterChange({
      schemas: [
        { variable: 'source' },
        { variable: 'dependent', default: 'default', reset_on_change: ['source'] },
      ],
      previousValue: { source: 'first', dependent: 'selected' },
      nextValue: { source: 'second', dependent: 'selected' },
    })

    expect(nextValue).toEqual({ source: 'second', dependent: 'default' })
  })

  it('should preserve a dependent explicitly changed in the same update', () => {
    const nextValue = applyParameterChange({
      schemas: [
        { variable: 'source' },
        { variable: 'dependent', default: 'default', reset_on_change: ['source'] },
      ],
      previousValue: { source: 'first', dependent: 'selected' },
      nextValue: { source: 'second', dependent: 'manual' },
    })

    expect(nextValue).toEqual({ source: 'second', dependent: 'manual' })
  })

  it('should compare object values independent of property insertion order', () => {
    const nextValue = { source: { nested: 1, label: 'same' }, dependent: 'selected' }
    const result = applyParameterChange({
      schemas: [
        { variable: 'source' },
        { variable: 'dependent', default: 'default', reset_on_change: ['source'] },
      ],
      previousValue: { source: { label: 'same', nested: 1 }, dependent: 'selected' },
      nextValue,
    })

    expect(result).toBe(nextValue)
  })

  it('should reset transitive dependents once without looping through cycles', () => {
    const nextValue = applyParameterChange({
      schemas: [
        { variable: 'source', default: 'source-default', reset_on_change: ['leaf'] },
        { variable: 'middle', default: 'middle-default', reset_on_change: ['source'] },
        { variable: 'leaf', default: 'leaf-default', reset_on_change: ['middle'] },
      ],
      previousValue: { source: 'first', middle: 'middle', leaf: 'leaf' },
      nextValue: { source: 'second', middle: 'middle', leaf: 'leaf' },
    })

    expect(nextValue).toEqual({
      source: 'second',
      middle: 'middle-default',
      leaf: 'leaf-default',
    })
  })
})
