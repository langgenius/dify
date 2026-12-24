import type { PluginInstallTaskStartResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Plugin, PluginManifestInMarket } from '../../../types'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useEffect, useEffectEvent, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import useCheckInstalled from '@/app/components/plugins/install-plugin/hooks/use-check-installed'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { getRequestErrorMessage } from '@/service/http-error'
import { usePluginTaskList } from '@/service/use-plugins'
import { isEqualOrLaterThanVersion } from '@/utils/semver'
import Card from '../../../card'
import { TaskStatus } from '../../../types'
import checkTaskStatus from '../../base/check-task-status'
import Version from '../../base/version'
import useInstallPluginLimit from '../../hooks/use-install-plugin-limit'
import { pluginManifestInMarketToPluginProps } from '../../utils'

const i18nPrefix = 'installModal'

type Props = {
  uniqueIdentifier: string
  payload: PluginManifestInMarket | Plugin
  onCancel: () => void
  onStartToInstall?: () => void
  onTaskStarted: () => void
  onInstalled: (notRefresh?: boolean) => void
  onFailed: (message?: string) => void
}

const Installed = ({
  uniqueIdentifier,
  payload,
  onCancel,
  onStartToInstall,
  onTaskStarted,
  onInstalled,
  onFailed,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin'])
  const toInstallVersion = payload.version || payload.latest_version
  const pluginId = (payload as Plugin).plugin_id
  const { installedInfo, isLoading } = useCheckInstalled({
    pluginIds: [pluginId],
    enabled: !!pluginId,
  })
  const installedInfoPayload = installedInfo?.[pluginId]
  const installedVersion = installedInfoPayload?.installedVersion
  const installedUniqueIdentifier = installedInfoPayload?.uniqueIdentifier
  const hasInstalled = !!installedVersion

  const { mutateAsync: installPackageFromMarketPlace } = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const { mutateAsync: updatePackageFromMarketPlace } = useMutation(
    consoleQuery.workspaces.current.plugin.upgrade.marketplace.post.mutationOptions(),
  )
  const [isInstalling, setIsInstalling] = useState(false)
  const { check, stop } = checkTaskStatus()
  const { handleInstallTaskStart } = usePluginTaskList(payload.category)
  const { data: pluginDeclaration } = useQuery(
    consoleQuery.workspaces.current.plugin.marketplace.pkg.get.queryOptions({
      input: uniqueIdentifier
        ? { query: { plugin_unique_identifier: uniqueIdentifier } }
        : skipToken,
    }),
  )

  const notifyInstalled = useEffectEvent(() => {
    onInstalled()
  })

  useEffect(() => {
    if (hasInstalled && uniqueIdentifier === installedUniqueIdentifier) notifyInstalled()
  }, [hasInstalled, uniqueIdentifier, installedUniqueIdentifier])

  const handleCancel = () => {
    stop()
    onCancel()
  }

  const handleInstall = async () => {
    if (isInstalling) return
    onStartToInstall?.()
    setIsInstalling(true)
    const presentation = {
      identifier: uniqueIdentifier,
      declaration: pluginDeclaration?.manifest ?? { category: payload.category, icon: '' },
    }
    try {
      let taskId
      let isInstalled
      let installResponse: PluginInstallTaskStartResponse | undefined
      if (hasInstalled) {
        const response = await updatePackageFromMarketPlace({
          body: {
            original_plugin_unique_identifier: installedInfoPayload.uniqueIdentifier,
            new_plugin_unique_identifier: uniqueIdentifier,
          },
        })
        installResponse = response
        const { all_installed, task_id } = response
        handleInstallTaskStart(response, presentation)
        taskId = task_id
        isInstalled = all_installed
      } else {
        const response = await installPackageFromMarketPlace({
          body: { plugin_unique_identifiers: [uniqueIdentifier] },
        })
        installResponse = response
        const { all_installed, task_id } = response
        handleInstallTaskStart(response, presentation)
        taskId = task_id
        isInstalled = all_installed
      }

      if (isInstalled) {
        onInstalled()
        return
      }

      if (installResponse?.task) {
        onTaskStarted()
        return
      }

      const { status, error } = await check({
        taskId,
        pluginUniqueIdentifier: uniqueIdentifier,
      })
      if (status === TaskStatus.failed) {
        onFailed(error)
        return
      }
      onInstalled(true)
    } catch (e) {
      if (typeof e === 'string') {
        onFailed(e)
        return
      }
      onFailed(getRequestErrorMessage(e))
    }
  }

  const { data: currentVersion } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.meta.currentVersion ?? '',
  })
  const isDifyVersionCompatible = useMemo(() => {
    if (!pluginDeclaration || !currentVersion) return true
    return isEqualOrLaterThanVersion(
      currentVersion,
      pluginDeclaration?.manifest.meta.minimum_dify_version ?? '0.0.0',
    )
  }, [currentVersion, pluginDeclaration])

  const { canUpdate } = usePluginAccess()
  const { canInstall } = useInstallPluginLimit({
    ...payload,
    from: 'marketplace',
  })
  return (
    <>
      <div className="flex flex-col items-start justify-center gap-4 self-stretch px-6 py-3">
        <div className="system-md-regular text-text-secondary">
          <p>{t(($) => $[`${i18nPrefix}.readyToInstall`], { ns: 'plugin' })}</p>
          {!isDifyVersionCompatible && (
            <p className="system-md-regular text-text-warning">
              {t(($) => $.difyVersionNotCompatible, {
                ns: 'plugin',
                minimalDifyVersion:
                  pluginDeclaration?.manifest.meta.minimum_dify_version ?? '0.0.0',
              })}
            </p>
          )}
        </div>
        <div className="flex flex-wrap content-start items-start gap-1 self-stretch rounded-2xl bg-background-section-burn p-2">
          <Card
            className="w-full"
            payload={pluginManifestInMarketToPluginProps(payload as PluginManifestInMarket)}
            titleLeft={
              !isLoading && (
                <Version
                  hasInstalled={hasInstalled}
                  installedVersion={installedVersion}
                  toInstallVersion={toInstallVersion}
                />
              )
            }
            limitedInstall={!canInstall}
          />
        </div>
      </div>
      {/* Action Buttons */}
      <div className="flex items-center justify-end gap-2 self-stretch p-6 pt-5">
        {!isInstalling && (
          <Button variant="secondary" className="min-w-18" onClick={handleCancel}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
        )}
        <Button
          variant="primary"
          className="flex min-w-18"
          disabled={isInstalling || isLoading || !canInstall || (hasInstalled && !canUpdate)}
          onClick={handleInstall}
        >
          {isInstalling && (
            <span aria-hidden className="i-ri-loader-2-line size-4 animate-spin-slow" />
          )}
          <span>
            {t(($) => $[`${i18nPrefix}.${isInstalling ? 'installing' : 'install'}`], {
              ns: 'plugin',
            })}
          </span>
        </Button>
      </div>
    </>
  )
}
export default memo(Installed)
