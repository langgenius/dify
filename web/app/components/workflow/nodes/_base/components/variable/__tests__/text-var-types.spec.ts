import type { Var } from '@/app/components/workflow/types'
import { VarType } from '@/app/components/workflow/types'
import { isTextOrFileVar, isTextVar, isTextVarType } from '../text-var-types'

describe('text-var-types', () => {
  it.each([VarType.string, VarType.number, VarType.integer, VarType.secret])(
    'accepts %s as a text-interpolatable variable type',
    (type) => {
      expect(isTextVarType(type)).toBe(true)
      expect(isTextVar({ variable: 'field', type } as Var)).toBe(true)
      expect(isTextOrFileVar({ variable: 'field', type } as Var)).toBe(true)
    },
  )

  it.each([VarType.file, VarType.arrayFile])(
    'accepts %s only when file variables are allowed alongside text variables',
    (type) => {
      expect(isTextVarType(type)).toBe(false)
      expect(isTextVar({ variable: 'field', type } as Var)).toBe(false)
      expect(isTextOrFileVar({ variable: 'field', type } as Var)).toBe(true)
    },
  )

  it.each([
    VarType.boolean,
    VarType.object,
    VarType.array,
    VarType.arrayString,
    VarType.arrayNumber,
    VarType.arrayObject,
  ])('rejects %s as a non-text variable type', (type) => {
    expect(isTextVarType(type)).toBe(false)
    expect(isTextVar({ variable: 'field', type } as Var)).toBe(false)
    expect(isTextOrFileVar({ variable: 'field', type } as Var)).toBe(false)
  })
})
