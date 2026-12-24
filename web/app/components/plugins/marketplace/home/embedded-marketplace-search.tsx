import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { MarketplaceSearchSelection } from './marketplace-search-autocomplete'
import type { Plugin } from '@/app/components/plugins/types'
import { useCallback, useState } from 'react'
import { useNavigate } from 'react-router'
import { useLocale, useTranslation } from '#i18n'
import useCheckInstalled from '@/app/components/plugins/install-plugin/hooks/use-check-installed'
import { useSearchPluginText } from '../atoms'
import MarketplaceDetailDialog from '../detail-dialog'
import { toPluginCard } from '../plugin-card-adapter'
import TemplateDetailDialog from '../templates/template-detail-dialog'
import { useOptionalTemplateDetailRoute } from '../templates/use-optional-template-detail-route'
import { useMarketplaceDetailNavigation } from '../use-detail-navigation'
import { MarketplaceSearchAutocomplete } from './marketplace-search-autocomplete'

const normalizePlugin = (plugin: Plugin): Plugin => ({
  ...plugin,
  plugin_id: plugin.plugin_id || `${plugin.org}/${plugin.name}`,
  label: plugin.label ?? {},
  brief: plugin.brief ?? {},
  description: plugin.description ?? {},
  tags: plugin.tags ?? [],
  badges: plugin.badges ?? null,
})

export default function EmbeddedMarketplaceSearch() {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()
  const navigate = useNavigate()
  const navigation = useMarketplaceDetailNavigation()
  const [query, setQuery] = useSearchPluginText()
  const [value, setValue] = useState(query ?? '')
  const [valueQuery, setValueQuery] = useState(query)
  if (query !== valueQuery) {
    setValueQuery(query)
    setValue(query ?? '')
  }
  const templateDetailRoute = useOptionalTemplateDetailRoute()
  const [selectedPlugin, setSelectedPlugin] = useState<Plugin | null>(null)
  const [selectedTemplate, setSelectedTemplate] = useState<MarketplaceTemplate | null>(null)
  const { installedInfo } = useCheckInstalled({
    pluginIds: selectedPlugin ? [selectedPlugin.plugin_id] : [],
    enabled: Boolean(selectedPlugin),
  })

  const handleSuggestionSelect = useCallback(
    (selection: MarketplaceSearchSelection) => {
      if (selection.kind === 'plugin') {
        if (navigation.openPlugin(selection.plugin)) return { preserveQuery: true }
        setSelectedTemplate(null)
        setSelectedPlugin(normalizePlugin(toPluginCard(selection.plugin)))
        return
      }

      if (navigation.openTemplate(selection.template)) return { preserveQuery: true }
      setSelectedPlugin(null)
      if (templateDetailRoute) {
        templateDetailRoute.open(selection.template)
        return
      }
      setSelectedTemplate(selection.template)
    },
    [navigation, templateDetailRoute],
  )

  return (
    <>
      <form
        className="relative w-full shrink-0"
        onSubmit={(event) => {
          event.preventDefault()
          // The templates page reads the query from the router.
          void setQuery(value.trim() || null, { shallow: false })
        }}
      >
        <MarketplaceSearchAutocomplete
          key={query ?? ''}
          inputName="q"
          locale={locale}
          onSuggestionSelect={handleSuggestionSelect}
          onValueChange={setValue}
          placeholder={t(($) => $['marketplace.home.searchPlaceholder'], { ns: 'plugin' })}
          scope="all"
          value={value}
        />
      </form>
      {selectedPlugin && (
        <MarketplaceDetailDialog
          isInstalled={Boolean(installedInfo?.[selectedPlugin.plugin_id])}
          open
          plugin={selectedPlugin}
          onOpenChange={(open) => {
            if (!open) setSelectedPlugin(null)
          }}
        />
      )}
      {selectedTemplate && (
        <TemplateDetailDialog
          open
          template={selectedTemplate}
          onInstall={() => {
            const templateId = selectedTemplate.id
            setSelectedTemplate(null)
            void navigate(`/apps?template-id=${encodeURIComponent(templateId)}`)
          }}
          onOpenChange={(open) => {
            if (!open) setSelectedTemplate(null)
          }}
        />
      )}
    </>
  )
}
