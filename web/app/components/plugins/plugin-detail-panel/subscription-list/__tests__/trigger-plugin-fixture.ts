import type { ParametersSchema, PluginDeclaration, PluginDetail } from '../../../types'
import type { TriggerPlugin } from '../types'
import { PluginCategoryEnum } from '../../../types'
import { createPluginDetail } from '../../__tests__/endpoint-fixture'

export const createTriggerPlugin = (overrides: Partial<TriggerPlugin> = {}): TriggerPlugin => ({
  pluginId: 'test/plugin',
  name: 'Test plugin',
  provider: 'provider-1',
  ...overrides,
})

/** Reads the schema fields the forms use; the rest of a declared field is not relevant here. */
export const createSchema = (name: string, label: string, type: ParametersSchema['type']) =>
  ({ name, label, type, required: true }) as unknown as ParametersSchema

export const createTriggerPluginDetail = (
  trigger: Partial<PluginDeclaration['trigger']> = {},
): PluginDetail => {
  const detail = createPluginDetail()
  return {
    ...detail,
    declaration: {
      ...detail.declaration,
      category: PluginCategoryEnum.trigger,
      trigger: trigger as PluginDeclaration['trigger'],
    },
  }
}
