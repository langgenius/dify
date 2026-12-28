import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { MarketplaceSearchSelection } from '../home/marketplace-search-autocomplete'
import type { CreatorCreation, CreatorCreationAction, LoadedCreatorProfile } from './model'
import type { Plugin } from '@/app/components/plugins/types'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import useCheckInstalled from '@/app/components/plugins/install-plugin/hooks/use-check-installed'
import { PluginDetailDialogContent } from '../detail-dialog'
import { toPluginCard } from '../plugin-card-adapter'
import { TemplateDetailDialogContent } from '../templates/template-detail-dialog'
import { useMarketplaceDetailNavigation } from '../use-detail-navigation'
import CreatorProfileHeader from './header'
import CreatorProfileView from './view'

type DifyCreatorProfileProps = {
  loadedProfile: LoadedCreatorProfile
  locale: string
}

const normalizePlugin = (plugin: Plugin): Plugin => ({
  ...plugin,
  label: plugin.label ?? {},
  brief: plugin.brief ?? {},
  description: plugin.description ?? {},
  tags: plugin.tags ?? [],
  badges: plugin.badges ?? null,
})

export default function DifyCreatorProfile({ loadedProfile, locale }: DifyCreatorProfileProps) {
  const navigate = useNavigate()
  const navigation = useMarketplaceDetailNavigation()
  const [pluginHandle] = useState(() => createDialogHandle<Plugin>())
  const [templateHandle] = useState(() => createDialogHandle<MarketplaceTemplate>())
  const [sourceProfile, setSourceProfile] = useState(loadedProfile)
  const [pluginsByCreationId, setPluginsByCreationId] = useState(loadedProfile.pluginsByCreationId)
  const [templatesByCreationId, setTemplatesByCreationId] = useState(
    loadedProfile.templatesByCreationId,
  )
  if (loadedProfile !== sourceProfile) {
    setSourceProfile(loadedProfile)
    setPluginsByCreationId(loadedProfile.pluginsByCreationId)
    setTemplatesByCreationId(loadedProfile.templatesByCreationId)
  }

  const profilePlugins = Object.values(pluginsByCreationId)
  const pluginIds = useMemo(
    () =>
      Array.from(
        new Set(
          profilePlugins
            .filter((plugin) => !navigation.pluginHref(plugin))
            .map((plugin) => plugin.plugin_id),
        ),
      ).sort(),
    [navigation, profilePlugins],
  )
  const { installedInfo } = useCheckInstalled({
    pluginIds,
    enabled: pluginIds.length > 0,
  })

  const selectCreation = (creation: CreatorCreation) => {
    if (creation.kind === 'plugin') {
      const plugin = pluginsByCreationId[creation.id]
      if (plugin) pluginHandle.openWithPayload(normalizePlugin(plugin))
      return
    }

    const template = templatesByCreationId[creation.id]
    if (template) templateHandle.openWithPayload(template)
  }

  const selectSearchResult = (selection: MarketplaceSearchSelection) => {
    if (selection.kind === 'plugin') {
      if (navigation.openPlugin(selection.plugin)) return { preserveQuery: true }
      pluginHandle.openWithPayload(normalizePlugin(toPluginCard(selection.plugin)))
      return
    }
    if (navigation.openTemplate(selection.template)) return { preserveQuery: true }
    templateHandle.openWithPayload(selection.template)
  }

  const getCreationAction = (creation: CreatorCreation): CreatorCreationAction => {
    const target = creation.target
    const href =
      target.type === 'plugin'
        ? navigation.pluginHref({ org: target.org, name: target.name, type: target.pluginType })
        : navigation.templateHref({ id: target.id, publisher_unique_handle: target.publisher })
    return href
      ? { type: 'link', href, target: '_blank' }
      : { type: 'select', onSelect: () => selectCreation(creation) }
  }

  return (
    <>
      <CreatorProfileView
        profile={loadedProfile.viewModel}
        homeHref="/marketplace"
        isMarketplacePlatform
        inventory={loadedProfile.inventory}
        locale={locale}
        onRecordsLoaded={(records) => {
          setPluginsByCreationId((current) => ({ ...current, ...records.pluginsByCreationId }))
          setTemplatesByCreationId((current) => ({
            ...current,
            ...records.templatesByCreationId,
          }))
        }}
        getCreationAction={getCreationAction}
        header={<CreatorProfileHeader locale={locale} onSuggestionSelect={selectSearchResult} />}
      />

      <Dialog handle={pluginHandle}>
        {({ payload: plugin }) =>
          plugin && (
            <PluginDetailDialogContent
              // A search can also find plugins of other creators, which are not in this list.
              isInstalled={
                installedInfo && pluginIds.includes(plugin.plugin_id)
                  ? plugin.plugin_id in installedInfo
                  : undefined
              }
              plugin={plugin}
            />
          )
        }
      </Dialog>
      <Dialog handle={templateHandle}>
        {({ payload: template }) =>
          template && (
            <TemplateDetailDialogContent
              template={template}
              onInstall={() => {
                templateHandle.close()
                void navigate(`/apps?template-id=${encodeURIComponent(template.id)}`)
              }}
            />
          )
        }
      </Dialog>
    </>
  )
}
