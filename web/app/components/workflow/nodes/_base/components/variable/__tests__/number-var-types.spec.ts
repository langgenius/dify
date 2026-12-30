import { VarType } from '@/app/components/workflow/types'
import { isNumberVar, isNumberVarType } from '../number-var-types'

describe('number-var-types', () => {
  it('accepts number and integer variable types and rejects non-numeric types', () => {
    expect(isNumberVarType(VarType.number)).toBe(true)
    expect(isNumberVarType(VarType.integer)).toBe(true)

    expect(isNumberVarType(VarType.string)).toBe(false)
    expect(isNumberVarType(VarType.boolean)).toBe(false)
    expect(isNumberVarType(VarType.object)).toBe(false)
    expect(isNumberVarType(VarType.arrayNumber)).toBe(false)
    expect(isNumberVarType(undefined)).toBe(false)
  })

  it('filters numeric variable payloads', () => {
    expect(isNumberVar({ type: VarType.number })).toBe(true)
    expect(isNumberVar({ type: VarType.integer })).toBe(true)
    expect(isNumberVar({ type: VarType.string })).toBe(false)
    expect(isNumberVar({ type: VarType.boolean })).toBe(false)
  })
})
