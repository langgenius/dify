import type { ActionItem, PluginSearchResult } from './types'
import type { Plugin } from '@/app/components/plugins/types'
import Icon from '@/app/components/plugins/card/base/card-icon'
import { getDarkIconUrl } from '@/app/components/plugins/marketplace/plugin-identity-icon/asset-url'
import { renderI18nObject } from '@/i18n/metadata'

export const parsePluginSearchResults = (
  plugins: Plugin[],
  locale: string,
): PluginSearchResult[] => {
  return plugins.map((plugin) => {
    return {
      id: plugin.name,
      title: renderI18nObject(plugin.label, locale) || plugin.name,
      description: renderI18nObject(plugin.brief, locale) || '',
      type: 'plugin' as const,
      icon: (
        <Icon
          src={plugin.icon}
          darkSrc={getDarkIconUrl(plugin.icon, plugin.icon_dark)}
          category={plugin.type === 'bundle' ? 'bundle' : plugin.category}
        />
      ),
      data: plugin,
    }
  })
}

export const pluginAction: ActionItem = {
  key: '@plugin',
  shortcut: '@plugin',
  title: 'Search Plugins',
  description: 'Search and navigate to your plugins',
  source: 'remote',
}
