import { Badge } from '@langgenius/dify-ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { ModelFeatureEnum, ModelFeatureTextEnum } from '../declarations'

const FEATURE_META: Record<string, { iconClassName: string; label: string }> = {
  [ModelFeatureEnum.vision]: {
    iconClassName: 'i-ri-image-circle-ai-line',
    label: ModelFeatureTextEnum.vision,
  },
  [ModelFeatureEnum.document]: {
    iconClassName: 'i-ri-file-text-line',
    label: ModelFeatureTextEnum.document,
  },
  [ModelFeatureEnum.audio]: {
    iconClassName: 'i-ri-voice-ai-fill',
    label: ModelFeatureTextEnum.audio,
  },
  [ModelFeatureEnum.video]: {
    iconClassName: 'i-ri-film-ai-line',
    label: ModelFeatureTextEnum.video,
  },
}

type FeatureIconProps = {
  feature: string
  showFeaturesLabel?: boolean
}
function FeatureIcon({ feature, showFeaturesLabel }: FeatureIconProps) {
  const { t } = useTranslation(['modelProvider'])
  const meta = FEATURE_META[feature]

  if (!meta) return null

  if (showFeaturesLabel) {
    return (
      <Badge>
        <span className={`${meta.iconClassName} size-3`} aria-hidden="true" />
        <span>{meta.label}</span>
      </Badge>
    )
  }

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span className="inline-block cursor-help">
            <Badge>
              <span className={`${meta.iconClassName} size-3`} aria-hidden="true" />
            </Badge>
          </span>
        }
      />
      <TooltipContent>
        {t(($) => $['modelProvider.featureSupported'], {
          ns: 'modelProvider',
          feature: meta.label,
        })}
      </TooltipContent>
    </Tooltip>
  )
}

export default FeatureIcon
