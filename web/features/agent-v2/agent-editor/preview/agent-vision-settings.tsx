import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useFeatures, useFeaturesStore } from '@/app/components/base/features/hooks'
import {
  ModelFeatureEnum,
  ModelTypeEnum,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useDefaultModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { consoleQuery } from '@/service/console'
import { Resolution } from '@/types/app'

type AgentVisionSettingsProps = {
  model?: DefaultModel
  disabled: boolean
  onChange: () => void
}

export function AgentVisionSettings({ model, disabled, onChange }: AgentVisionSettingsProps) {
  const { t } = useTranslation(['fileUpload'])
  const file = useFeatures((state) => state.features.file)
  const featuresStore = useFeaturesStore()
  const hasImageUploads =
    !!file?.enabled &&
    (!file.allowed_file_types?.length || file.allowed_file_types.includes('image'))
  const { data: defaultModel } = useDefaultModel(ModelTypeEnum.textGeneration, {
    enabled: hasImageUploads && !model,
  })
  const selectedModel =
    model ??
    (defaultModel && {
      provider: defaultModel.provider.provider,
      model: defaultModel.model,
    })
  const { data: catalog } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
      enabled: hasImageUploads,
    }),
  )
  const modelInfo = catalog?.data
    .find((provider) => provider.provider === selectedModel?.provider)
    ?.models.find((item) => item.model === selectedModel?.model)

  if (!hasImageUploads || !modelInfo) return null

  const supportsVision = modelInfo.features?.includes(ModelFeatureEnum.vision)
  const handleResolutionChange = (detail: Resolution) => {
    const state = featuresStore?.getState()
    if (disabled || !state?.features.file?.enabled) return

    state.setFeatures({
      ...state.features,
      file: {
        ...state.features.file,
        image: { ...state.features.file.image, detail },
      },
    })
    onChange()
  }

  return (
    <div className="mb-1 rounded-xl border-s-[0.5px] border-t-[0.5px] border-effects-highlight bg-background-section-burn p-3">
      <h3 className="mb-2 system-sm-semibold text-text-primary">{t(($) => $['vision.name'])}</h3>
      {supportsVision ? (
        <Field name="imageResolution">
          <Fieldset
            render={
              <RadioGroup<Resolution>
                value={file.image?.detail ?? Resolution.low}
                disabled={disabled}
                onValueChange={handleResolutionChange}
                className="flex-wrap gap-x-4 gap-y-2"
              />
            }
          >
            <FieldsetLegend className="w-full">
              {t(($) => $['vision.visionSettings.resolution'])}
            </FieldsetLegend>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2">
                <Radio<Resolution> value={Resolution.high} />
                {t(($) => $['vision.visionSettings.high'])}
              </FieldLabel>
            </FieldItem>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2">
                <Radio<Resolution> value={Resolution.low} />
                {t(($) => $['vision.visionSettings.low'])}
              </FieldLabel>
            </FieldItem>
          </Fieldset>
        </Field>
      ) : (
        <p role="status" className="system-xs-regular text-text-warning">
          {t(($) => $['vision.onlySupportVisionModelTip'])}
        </p>
      )}
    </div>
  )
}
