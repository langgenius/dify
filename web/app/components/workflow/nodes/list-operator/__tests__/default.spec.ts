import type { ListFilterNodeType } from '../types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { createReactI18nextMock } from '@/test/i18n-mock'
import nodeDefault from '../default'
import { OrderBy } from '../types'

const t = createReactI18nextMock({
  'workflow.errorMsg.fieldRequired': '{{field}} is required',
})
  .getI18n()
  .getFixedT(null, 'workflow')

const validate = (extract_by: ListFilterNodeType['extract_by']) =>
  nodeDefault.checkValid(
    {
      title: 'List Operator',
      desc: '',
      type: BlockEnum.ListFilter,
      variable: ['code', 'items'],
      var_type: VarType.arrayNumber,
      item_var_type: VarType.number,
      filter_by: { enabled: false, conditions: [] },
      extract_by,
      order_by: { enabled: false, key: '', value: OrderBy.ASC },
      limit: { enabled: false, size: 10 },
    },
    t,
  )

describe('List Operator extraction validation', () => {
  it.each(['', '   '])(
    'requires a serial when extraction is enabled and the value is %j',
    (serial) => {
      expect(validate({ enabled: true, serial })).toEqual({
        isValid: false,
        errorMessage: 'workflowLogic.nodes.listFilter.extractsCondition is required',
      })
    },
  )

  it.each(['2', '{{#code.index#}}'])('accepts the extraction serial %j', (serial) => {
    expect(validate({ enabled: true, serial }).isValid).toBe(true)
  })

  it('allows an omitted serial that defaults to the first item', () => {
    expect(validate({ enabled: true }).isValid).toBe(true)
  })

  it('ignores an empty serial when extraction is disabled', () => {
    expect(validate({ enabled: false, serial: '' }).isValid).toBe(true)
  })
})
