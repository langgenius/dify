import type { ModelItem } from '../../declarations'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import { getSortableModelGroups } from '../model-order'

const model = (
  name: string,
  modelType: ModelItem['model_type'],
  fetchFrom: ModelItem['fetch_from'] = ConfigurationMethodEnum.customizableModel,
): ModelItem => ({
  model: name,
  label: { en_US: name, zh_Hans: name },
  model_type: modelType,
  fetch_from: fetchFrom,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
})

describe('getSortableModelGroups', () => {
  it('groups custom models by type in their displayed order and skips predefined models', () => {
    const groups = getSortableModelGroups([
      model('predefined', ModelTypeEnum.textGeneration, ConfigurationMethodEnum.predefinedModel),
      model('b', ModelTypeEnum.textGeneration),
      model('embed-1', ModelTypeEnum.textEmbedding),
      model('a', ModelTypeEnum.textGeneration),
      model('embed-2', ModelTypeEnum.textEmbedding),
    ])

    expect(
      groups.map(({ modelType, models }) => [modelType, models.map((item) => item.model)]),
    ).toEqual([
      [ModelTypeEnum.textGeneration, ['b', 'a']],
      [ModelTypeEnum.textEmbedding, ['embed-1', 'embed-2']],
    ])
  })

  it('omits a type with a single custom model, since it has no order to change', () => {
    const groups = getSortableModelGroups([
      model('only', ModelTypeEnum.rerank),
      model('shared', ModelTypeEnum.textGeneration, ConfigurationMethodEnum.predefinedModel),
      model('custom', ModelTypeEnum.textGeneration),
    ])

    expect(groups).toEqual([])
  })
})
