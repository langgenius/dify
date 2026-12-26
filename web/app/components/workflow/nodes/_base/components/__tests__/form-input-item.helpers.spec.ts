// @vitest-environment node

import type {
  CredentialFormSchema,
  FormOption,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Var } from '@/app/components/workflow/types'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { VarType } from '@/app/components/workflow/types'
import { VarKindType } from '../../types'
import {
  filterVisibleOptions,
  getCheckboxListOptions,
  getCheckboxListValue,
  getFilterVar,
  getFormInputState,
  getSelectedLabels,
  getTargetVarType,
  getVarKindType,
  mapSelectItems,
  normalizeVariableSelectorValue,
} from '../form-input-item.helpers'

const createSchema = (
  overrides: Partial<
    CredentialFormSchema & {
      _type?: FormTypeEnum
      multiple?: boolean
      options?: FormOption[]
    }
  > = {},
) => ({
  label: { en_US: 'Field', zh_Hans: '字段' },
  name: 'field',
  required: false,
  show_on: [],
  type: FormTypeEnum.textInput,
  variable: 'field',
  ...overrides,
})

const createOption = (value: string, overrides: Partial<FormOption> = {}): FormOption => ({
  label: { en_US: value, zh_Hans: value },
  show_on: [],
  value,
  ...overrides,
})

describe('form-input-item helpers', () => {
  it('should derive field state and target var type', () => {
    const numberState = getFormInputState(createSchema({ type: FormTypeEnum.textNumber }), {
      type: VarKindType.constant,
      value: 1,
    })
    const filesState = getFormInputState(createSchema({ type: FormTypeEnum.files }), {
      type: VarKindType.variable,
      value: ['node', 'files'],
    })

    expect(numberState.isNumber).toBe(true)
    expect(numberState.showTypeSwitch).toBe(true)
    expect(getTargetVarType(numberState)).toBe(VarType.number)
    expect(filesState.isFile).toBe(true)
    expect(filesState.showVariableSelector).toBe(true)
    expect(getTargetVarType(filesState)).toBe(VarType.arrayFile)

    const multipleSelectState = getFormInputState(
      createSchema({ multiple: true, type: FormTypeEnum.select }),
      { type: VarKindType.variable, value: ['node', 'formats'] },
    )
    expect(getTargetVarType(multipleSelectState)).toBe(VarType.arrayString)
    expect(getFilterVar(multipleSelectState)?.({ type: VarType.arrayString } as Var)).toBe(true)
    expect(getFilterVar(multipleSelectState)?.({ type: VarType.array } as Var)).toBe(true)
    expect(getFilterVar(multipleSelectState)?.({ type: VarType.arrayNumber } as Var)).toBe(false)
    expect(getFilterVar(multipleSelectState)?.({ type: VarType.arrayObject } as Var)).toBe(false)
    expect(getFilterVar(multipleSelectState)?.({ type: VarType.string } as Var)).toBe(false)
  })

  it('should return filter functions and var kind types by schema mode', () => {
    const stringFilter = getFilterVar(
      getFormInputState(createSchema(), { type: VarKindType.mixed, value: '' }),
    )
    const booleanState = getFormInputState(
      createSchema({ _type: FormTypeEnum.boolean, type: FormTypeEnum.textInput }),
      { type: VarKindType.constant, value: true },
    )

    expect(stringFilter?.({ type: VarType.secret } as Var)).toBe(true)
    expect(stringFilter?.({ type: VarType.file } as Var)).toBe(false)
    expect(getVarKindType(booleanState)).toBe(VarKindType.constant)
    expect(getFilterVar(booleanState)?.({ type: VarType.boolean } as Var)).toBe(false)

    const fileState = getFormInputState(createSchema({ type: FormTypeEnum.file }), {
      type: VarKindType.variable,
      value: ['node', 'file'],
    })
    const objectState = getFormInputState(createSchema({ type: FormTypeEnum.object }), {
      type: VarKindType.constant,
      value: '{}',
    })
    const arrayState = getFormInputState(createSchema({ type: FormTypeEnum.array }), {
      type: VarKindType.constant,
      value: '[]',
    })
    const dynamicState = getFormInputState(createSchema({ type: FormTypeEnum.dynamicSelect }), {
      type: VarKindType.constant,
      value: 'selected',
    })

    expect(getFilterVar(fileState)?.({ type: VarType.file } as Var)).toBe(true)
    expect(getFilterVar(objectState)?.({ type: VarType.object } as Var)).toBe(true)
    expect(getFilterVar(arrayState)?.({ type: VarType.arrayString } as Var)).toBe(true)
    expect(getVarKindType(fileState)).toBe(VarKindType.variable)
    expect(getVarKindType(dynamicState)).toBe(VarKindType.constant)
    expect(
      getVarKindType(
        getFormInputState(createSchema({ type: FormTypeEnum.appSelector }), undefined),
      ),
    ).toBeUndefined()
  })

  it('should expose date field state', () => {
    const dateState = getFormInputState(createSchema({ type: FormTypeEnum.date }), {
      type: VarKindType.constant,
      value: '2024-01-01',
    })
    expect(dateState.isDate).toBe(true)
    expect(dateState.isDateRange).toBe(false)
    expect(getTargetVarType(dateState)).toBe(VarType.string)
    expect(getVarKindType(dateState)).toBe(VarKindType.constant)
    expect(getFilterVar(dateState)?.({ type: VarType.string } as Var)).toBe(true)

    const rangeState = getFormInputState(createSchema({ type: FormTypeEnum.dateRange }), {
      type: VarKindType.constant,
      value: '{}',
    })
    expect(rangeState.isDateRange).toBe(true)
    expect(rangeState.isDate).toBe(false)
    expect(getVarKindType(rangeState)).toBe(VarKindType.constant)
  })

  it('should filter and map visible options using show_on rules', () => {
    const options = [
      createOption('always'),
      createOption('premium', {
        show_on: [{ variable: 'mode', value: 'pro' }],
      }),
    ]
    const values = {
      mode: {
        type: VarKindType.constant,
        value: 'pro',
      },
    }

    expect(
      filterVisibleOptions(options, { mode: { type: VarKindType.constant, value: 'basic' } }),
    ).toEqual([options[0]])
    const visibleOptions = filterVisibleOptions(options, values)
    expect(mapSelectItems(visibleOptions, 'en_US')).toEqual([
      { name: 'always', value: 'always' },
      { name: 'premium', value: 'premium' },
    ])
  })

  it('should hide option-level show_on targets when sibling uses variable reference', () => {
    const options = [
      createOption('tier-x', {
        show_on: [{ variable: 'mode', value: 'pro' }],
      }),
    ]
    const values = {
      mode: { type: VarKindType.variable, value: ['node', 'x'] },
    }

    expect(filterVisibleOptions(options, values)).toHaveLength(0)
  })

  it('should treat boolean true as matching show_on string true', () => {
    const options = [
      createOption('beta', {
        show_on: [{ variable: 'flag', value: 'true' }],
      }),
    ]
    const values = {
      flag: { type: VarKindType.constant, value: true },
    }

    expect(filterVisibleOptions(options, values)).toHaveLength(1)
  })

  it('should compute selected labels and checkbox state from visible options', () => {
    const options = [createOption('alpha'), createOption('beta'), createOption('gamma')]

    expect(getSelectedLabels(['alpha', 'beta'], options, 'en_US')).toBe('alpha, beta')
    expect(getSelectedLabels(['alpha', 'beta', 'gamma'], options, 'en_US')).toBe('3 selected')
    expect(getCheckboxListOptions(options, 'en_US')).toEqual([
      { label: 'alpha', value: 'alpha' },
      { label: 'beta', value: 'beta' },
      { label: 'gamma', value: 'gamma' },
    ])
    expect(getCheckboxListValue(['alpha', 'missing'], ['beta'], options)).toEqual(['alpha'])
  })

  it('should normalize variable selector values', () => {
    expect(normalizeVariableSelectorValue([])).toEqual([])
    expect(normalizeVariableSelectorValue(['node', 'answer'])).toEqual(['node', 'answer'])
    expect(normalizeVariableSelectorValue('')).toBe('')
  })

  it('should derive remaining target variable types and label states', () => {
    const objectState = getFormInputState(createSchema({ type: FormTypeEnum.object }), undefined)
    const arrayState = getFormInputState(createSchema({ type: FormTypeEnum.array }), undefined)

    expect(getTargetVarType(objectState)).toBe(VarType.object)
    expect(getTargetVarType(arrayState)).toBe(VarType.arrayObject)
    expect(getSelectedLabels(undefined, [], 'en_US')).toBe('')
    expect(getCheckboxListValue('alpha', [], [createOption('alpha')])).toEqual(['alpha'])
  })

  it('should normalize string multiple flags for dynamic tree select', () => {
    const falseMultipleState = getFormInputState(
      createSchema({
        multiple: 'false' as unknown as boolean,
        type: FormTypeEnum.dynamicTreeSelect,
      }),
      { type: VarKindType.constant, value: ['node-a'] },
    )
    const trueMultipleState = getFormInputState(
      createSchema({
        multiple: 'true' as unknown as boolean,
        type: FormTypeEnum.dynamicTreeSelect,
      }),
      { type: VarKindType.constant, value: ['node-a'] },
    )

    expect(falseMultipleState.isMultipleSelect).toBe(false)
    expect(trueMultipleState.isMultipleSelect).toBe(true)
  })
})
