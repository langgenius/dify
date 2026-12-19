import { describe, expect, it } from 'vite-plus/test'
import { VarType } from '@/app/components/workflow/types'
import { isSupportedHttpBodyVariable } from './supported-body-vars'

describe('HTTP body variable support', () => {
  it('should accept integer and scalar text variables', () => {
    expect(isSupportedHttpBodyVariable(VarType.string)).toBe(true)
    expect(isSupportedHttpBodyVariable(VarType.number)).toBe(true)
    expect(isSupportedHttpBodyVariable(VarType.integer)).toBe(true)
    expect(isSupportedHttpBodyVariable(VarType.secret)).toBe(true)
  })

  it('should accept object and array object variables', () => {
    expect(isSupportedHttpBodyVariable(VarType.object)).toBe(true)
    expect(isSupportedHttpBodyVariable(VarType.arrayObject)).toBe(true)
  })

  it('should keep unsupported file variables excluded', () => {
    expect(isSupportedHttpBodyVariable(VarType.file)).toBe(false)
    expect(isSupportedHttpBodyVariable(VarType.arrayFile)).toBe(false)
  })
})
