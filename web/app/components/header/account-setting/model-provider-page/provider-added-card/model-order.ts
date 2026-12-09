import type { ModelItem, ModelTypeEnum } from '../declarations'
import { ConfigurationMethodEnum } from '../declarations'

export type ModelOrderGroup = {
  modelType: ModelTypeEnum
  models: ModelItem[]
}

// Custom models grouped by type in display order; types with a single model have nothing to sort.
export const getSortableModelGroups = (models: ModelItem[]): ModelOrderGroup[] => {
  const groups = new Map<ModelTypeEnum, ModelItem[]>()
  for (const model of models) {
    if (model.fetch_from !== ConfigurationMethodEnum.customizableModel) continue
    const group = groups.get(model.model_type)
    if (group) group.push(model)
    else groups.set(model.model_type, [model])
  }
  return [...groups]
    .filter(([, items]) => items.length > 1)
    .map(([modelType, items]) => ({ modelType, models: items }))
}
