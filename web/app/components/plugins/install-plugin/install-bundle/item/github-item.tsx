import type { ComponentProps } from 'react'
import type { GitHubItemAndMarketPlaceDependency, Plugin, VersionProps } from '../../../types'
import { useQuery } from '@tanstack/react-query'
import { memo, useEffect, useEffectEvent, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { consoleQuery } from '@/service/console'
import { usePluginInstallAccess } from '../../../plugin-page/install-sources'
import Loading from '../../base/loading'
import { pluginDeclarationToCardPluginProps } from '../../utils'
import LoadedItem from './loaded-item'

type Props = {
  value: ComponentProps<typeof LoadedItem>['value']
  canInstall: boolean
  dependency: GitHubItemAndMarketPlaceDependency
  versionInfo: VersionProps
  onFetchedPayload: (payload: Plugin) => void
  onFetchError: () => void
}

function Item(props: Props) {
  const { github, offerUpgrade } = usePluginInstallAccess()
  if (github) return <GitHubPackage {...props} />
  return <RestrictedGitHubItem repo={props.dependency.value.repo} offerUpgrade={offerUpgrade} />
}

function RestrictedGitHubItem({ repo, offerUpgrade }: { repo?: string; offerUpgrade: boolean }) {
  const { t } = useTranslation(['plugin', 'common'])
  return (
    <div className="flex items-center gap-3 rounded-xl bg-components-panel-on-panel-item-bg p-4 shadow-xs">
      <span aria-hidden="true" className="i-ri-github-fill size-5 shrink-0 text-text-secondary" />
      <div className="min-w-0 grow">
        <div className="system-sm-medium wrap-anywhere text-text-primary">
          {repo || t(($) => $['source.github'], { ns: 'plugin' })}
        </div>
        <div className="system-xs-regular text-text-tertiary">
          {offerUpgrade
            ? t(($) => $['compliance.sandboxUpgradeTooltip'], { ns: 'common' })
            : t(($) => $['installModal.installWarning'], { ns: 'plugin' })}
        </div>
      </div>
      {offerUpgrade && <UpgradeBtn isShort />}
    </div>
  )
}

function GitHubPackage({
  value,
  canInstall,
  dependency,
  versionInfo,
  onFetchedPayload,
  onFetchError,
}: Props) {
  const info = dependency.value
  const { data, error } = useQuery(
    consoleQuery.workspaces.current.plugin.upload.github.post.queryOptions({
      input: {
        body: {
          repo: info.repo!,
          version: info.release! || info.version!,
          package: info.packages! || info.package!,
        },
      },
      retry: 0,
    }),
  )
  const fetchedPayload = useMemo<Plugin | null>(
    () => (data ? pluginDeclarationToCardPluginProps(data.manifest, data.unique_identifier) : null),
    [data],
  )
  const payload = useMemo<Plugin | null>(
    () => fetchedPayload && { ...fetchedPayload, from: dependency.type },
    [fetchedPayload, dependency.type],
  )
  const notifyFetchedPayload = useEffectEvent((resolvedPayload: Plugin) => {
    onFetchedPayload(resolvedPayload)
  })
  const notifyFetchError = useEffectEvent(() => {
    onFetchError()
  })
  // The bundle installer collects each resolved package.
  useEffect(() => {
    if (fetchedPayload) notifyFetchedPayload(fetchedPayload)
  }, [fetchedPayload])
  useEffect(() => {
    if (error) notifyFetchError()
  }, [error])
  if (!payload) return <Loading />
  return (
    <LoadedItem payload={payload} versionInfo={versionInfo} value={value} canInstall={canInstall} />
  )
}
export default memo(Item)
