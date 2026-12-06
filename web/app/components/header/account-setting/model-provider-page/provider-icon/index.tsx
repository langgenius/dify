import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { renderI18nObject } from '@/i18n/metadata'
import { useLanguage } from '../hooks'

type ProviderIconProps = {
  provider: Pick<
    ModelProviderSummaryResponse,
    'provider' | 'icon_small' | 'icon_small_dark' | 'label'
  >
  className?: string
}
const ProviderIcon: FC<ProviderIconProps> = ({ provider, className }) => {
  const language = useLanguage()
  const label = renderI18nObject(provider.label, language)
  const lightIconUrl = provider.icon_small ? renderI18nObject(provider.icon_small, language) : ''
  const darkIconUrl = provider.icon_small_dark
    ? renderI18nObject(provider.icon_small_dark, language)
    : ''

  if (provider.provider === 'langgenius/anthropic/anthropic') {
    return (
      <div role="img" aria-label={label} className={cn('py-1.75', className)}>
        <span
          aria-hidden
          className="i-custom-public-llm-anthropic-light h-2.5 w-22.5 not-dark:hidden"
        />
        <span aria-hidden className="i-custom-public-llm-anthropic-dark h-2.5 w-22.5 dark:hidden" />
      </div>
    )
  }

  if (provider.provider === 'langgenius/openai/openai') {
    return (
      <div role="img" aria-label={label} className={className}>
        <span
          aria-hidden
          className="i-custom-vender-other-openai h-6 w-[calc(1.5rem*80/22)] text-text-inverted-dimmed"
        />
      </div>
    )
  }

  return (
    <div className={cn('inline-flex items-center gap-2', className)}>
      <PluginIdentityIcon size={24} src={lightIconUrl} darkSrc={darkIconUrl} category="model" />
      <div className="system-md-semibold text-text-primary">{label}</div>
    </div>
  )
}

export default ProviderIcon
