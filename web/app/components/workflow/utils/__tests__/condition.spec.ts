import type { ValueSelector } from '../../types'
import { VarType } from '../../types'
import { fillConditions, fillItemIds, withVariableTypes } from '../condition'

type Conditions = NonNullable<Parameters<typeof fillConditions>[0]>

describe('fillItemIds', () => {
  it('gives every item its own id, keeps stored ids, and answers the same on every load', () => {
    const load = () => {
      const items: { id?: string }[] = [{}, { id: 'condition-0' }, {}]
      fillItemIds(items, 'condition')
      return items.map((item) => item.id)
    }

    expect(new Set(load()).size).toBe(3)
    expect(load()[1]).toBe('condition-0')
    expect(load()).toEqual(load())
  })
})

describe('fillConditions', () => {
  it('knows the type of a true/false value and of a file detail without the variable', () => {
    const conditions: Conditions = [
      { comparison_operator: 'is', value: true },
      { comparison_operator: 'contains', value: false },
      { comparison_operator: '=', value: '200' },
      {
        comparison_operator: 'contains',
        sub_variable_condition: { conditions: [{ key: 'size' }, { key: 'name' }] },
      },
    ]

    fillConditions(conditions)

    expect(conditions.map((condition) => condition.varType)).toEqual([
      VarType.boolean,
      VarType.arrayBoolean,
      undefined,
      undefined,
    ])
    const nested = conditions[3]!.sub_variable_condition!.conditions!
    expect(nested.map((condition) => condition.varType)).toEqual([VarType.number, VarType.string])
    expect(nested.every((condition) => condition.id)).toBe(true)
  })

  it('keeps a stored type', () => {
    const conditions: Conditions = [{ varType: VarType.string, value: true }]
    fillConditions(conditions)
    expect(conditions[0]!.varType).toBe(VarType.string)
  })
})

describe('withVariableTypes', () => {
  it('looks up only a type that is not stored', () => {
    const typeOf = (selector: ValueSelector) =>
      selector[1] === 'status_code' ? VarType.number : VarType.object

    expect(
      withVariableTypes(
        [
          { variable_selector: ['http', 'status_code'] },
          { variable_selector: ['http', 'body'], varType: VarType.string },
          { variable_selector: [] },
        ],
        typeOf,
      ).map((condition) => condition.varType),
    ).toEqual([VarType.number, VarType.string, undefined])
  })
})
