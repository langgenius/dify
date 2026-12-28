import type {
  ModelProviderSummaryResponse,
  ProviderWithModelsResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelProvider } from '../declarations'
import type { ModelSelectorProvider } from '../model-selector/types'
import { cn } from '@langgenius/dify-ui/cn'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { renderI18nObject } from '@/i18n/metadata'
import { useLanguage } from '../hooks'

type ModelIconProps = {
  provider?:
    | ProviderWithModelsResponse
    | ModelProvider
    | ModelProviderSummaryResponse
    | ModelSelectorProvider
  modelName?: string
  className?: string
  size?: 16 | 20
  isDeprecated?: boolean
}
const ModelIcon = ({
  provider,
  className,
  modelName,
  size = 20,
  isDeprecated = false,
}: ModelIconProps) => {
  const language = useLanguage()
  const lightIconUrl = provider?.icon_small ? renderI18nObject(provider.icon_small, language) : ''
  const darkIconUrl = provider?.icon_small_dark
    ? renderI18nObject(provider.icon_small_dark, language)
    : ''

  if (
    provider?.provider &&
    ['openai', 'langgenius/openai/openai'].includes(provider.provider) &&
    modelName?.startsWith('o')
  )
    return (
      <span
        aria-hidden
        className={cn(
          'i-custom-public-llm-openai-yellow shrink-0',
          size === 16 ? 'size-4' : 'size-5',
          isDeprecated && 'opacity-50',
          className,
        )}
      />
    )

  return (
    <PluginIdentityIcon
      size={size}
      src={lightIconUrl}
      darkSrc={darkIconUrl}
      category="model"
      className={cn(isDeprecated && 'opacity-50', className)}
    />
  )
}

export default ModelIcon
