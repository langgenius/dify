import type { Plugin, PluginStatus } from '@/app/components/plugins/types'
import type { PluginLanguage } from '@/i18n/metadata'
import { Button } from '@langgenius/dify-ui/button'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { toPluginText } from '@/app/components/plugins/install-plugin/utils'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { PluginSource } from '@/app/components/plugins/types'
import { reportRequestError } from '@/app/query-error-toast'
import { fetchMarketplacePluginDetail } from '@/features/marketplace/lookups'
import { beginGitHubPluginIntent } from '../../../update-plugin/check-github-update'
import { usePluginInstallSources } from '../../install-sources'
import { PluginUpgradeBadge } from '../../plugin-upgrade-badge'
import PluginItem from './plugin-item'

type ErrorPluginItemProps = {
  plugin: PluginStatus
  getIconUrl: (icon: string) => string
  language: PluginLanguage
  onClear: () => void
}

const ErrorPluginItem = ({ plugin, getIconUrl, language, onClear }: ErrorPluginItemProps) => {
  const { t } = useTranslation(['plugin'])
  const source = plugin.source
  const [showInstallModal, setShowInstallModal] = useState(false)
  const [installPayload, setInstallPayload] = useState<{
    uniqueIdentifier: string
    manifest: Plugin
  } | null>(null)
  const [isFetching, setIsFetching] = useState(false)
  const { canInstall } = usePluginAccess()

  const handleInstallFromMarketplace = useCallback(async () => {
    const parts = plugin.plugin_id.split('/')
    if (parts.length < 2) return
    const [org, name] = parts
    setIsFetching(true)
    try {
      const response = await fetchMarketplacePluginDetail({ org: org!, name: name! })
      const info = response.data.plugin
      const manifest: Plugin = {
        plugin_id: plugin.plugin_id,
        type: info.category as Plugin['type'],
        category: info.category,
        name: name!,
        org: org!,
        version: info.latest_version,
        latest_version: info.latest_version,
        latest_package_identifier: info.latest_package_identifier,
        label: toPluginText(plugin.labels),
        brief: {},
        description: {},
        icon: plugin.icon,
        verified: true,
        introduction: '',
        repository: '',
        install_count: 0,
        endpoint: { settings: [] },
        tags: [],
        badges: [],
        verification: { authorized_category: 'langgenius' },
        from: 'marketplace',
      }
      setInstallPayload({ uniqueIdentifier: info.latest_package_identifier, manifest })
      setShowInstallModal(true)
    } catch (error) {
      reportRequestError(error)
    } finally {
      setIsFetching(false)
    }
  }, [plugin.plugin_id, plugin.labels, plugin.icon])

  const errorMsgKey:
    | 'task.errorMsg.marketplace'
    | 'task.errorMsg.github'
    | 'task.errorMsg.unknown' =
    source === PluginSource.marketplace
      ? 'task.errorMsg.marketplace'
      : source === PluginSource.github
        ? 'task.errorMsg.github'
        : 'task.errorMsg.unknown'

  const errorMsg = t(($) => $[errorMsgKey], { ns: 'plugin' })

  const renderAction = () => {
    if (source === PluginSource.marketplace && canInstall) {
      return (
        <div className="pt-1">
          <Button
            variant="secondary"
            size="sm"
            loading={isFetching}
            onClick={handleInstallFromMarketplace}
          >
            {t(($) => $['task.installFromMarketplace'], { ns: 'plugin' })}
          </Button>
        </div>
      )
    }
    if (source === PluginSource.github && canInstall) {
      return <InstallFromGitHubAction />
    }
    return undefined
  }

  return (
    <>
      <PluginItem
        plugin={plugin}
        getIconUrl={getIconUrl}
        language={language}
        statusIcon={
          <span className="flex size-4 items-center justify-center rounded-full border border-components-panel-bg bg-components-panel-bg">
            <span className="i-ri-error-warning-fill size-4 text-text-destructive" />
          </span>
        }
        statusText={
          <span className="block max-w-full min-w-0 wrap-anywhere wrap-break-word whitespace-pre-wrap">
            {plugin.message || errorMsg}
          </span>
        }
        statusClassName="text-text-destructive"
        action={renderAction()}
        onClear={onClear}
      />
      {installPayload && canInstall && (
        <InstallFromMarketplace
          open={showInstallModal}
          uniqueIdentifier={installPayload.uniqueIdentifier}
          manifest={installPayload.manifest}
          onClose={() => setShowInstallModal(false)}
          onSuccess={() => {
            setShowInstallModal(false)
            onClear()
          }}
        />
      )}
    </>
  )
}

// The task does not know the repository, so the dialog asks for it.
function InstallFromGitHubAction() {
  const { t } = useTranslation(['plugin'])
  const queryClient = useQueryClient()
  const { sources, openPricing } = usePluginInstallSources()
  const source = sources.find(({ action }) => action === 'github')
  if (!source) return null

  const label = t(($) => $['task.installFromGithub'], { ns: 'plugin' })

  return (
    <div className="pt-1">
      {source.requiresUpgrade ? (
        <Button variant="secondary" size="sm" onClick={openPricing}>
          {label}
          <PluginUpgradeBadge />
        </Button>
      ) : (
        <GitHubInstallDialog>
          <DialogTrigger
            render={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => beginGitHubPluginIntent(queryClient)}
              />
            }
          >
            {label}
          </DialogTrigger>
        </GitHubInstallDialog>
      )}
    </div>
  )
}

export default ErrorPluginItem
