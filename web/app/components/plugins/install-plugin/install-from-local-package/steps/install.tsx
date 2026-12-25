import type { PluginDeclaration } from '../../../types'
import { Button } from '@langgenius/dify-ui/button'
import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useEffect, useEffectEvent, useMemo, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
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
import { pluginManifestToCardPluginProps } from '../../utils'

const i18nPrefix = 'installModal'

type Props = {
  uniqueIdentifier: string
  payload: PluginDeclaration
  onCancel: () => void
  onStartToInstall?: () => void
  onInstalled: (notRefresh?: boolean) => void
  onFailed: (message?: string) => void
}

const Installed = ({
  uniqueIdentifier,
  payload,
  onCancel,
  onStartToInstall,
  onInstalled,
  onFailed,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin'])
  const toInstallVersion = payload.version
  const pluginId = `${payload.author}/${payload.name}`
  const { installedInfo, isLoading } = useCheckInstalled({
    pluginIds: [pluginId],
    enabled: !!pluginId,
  })
  const installedInfoPayload = installedInfo?.[pluginId]
  const installedVersion = installedInfoPayload?.installedVersion
  const installedUniqueIdentifier = installedInfoPayload?.uniqueIdentifier
  const hasInstalled = !!installedVersion

  const notifyInstalled = useEffectEvent(() => {
    onInstalled()
  })

  useEffect(() => {
    if (hasInstalled && uniqueIdentifier === installedUniqueIdentifier) notifyInstalled()
  }, [hasInstalled, uniqueIdentifier, installedUniqueIdentifier])

  const [isInstalling, setIsInstalling] = useState(false)
  const { mutateAsync: installPackageFromLocal } = useMutation(
    consoleQuery.workspaces.current.plugin.install.pkg.post.mutationOptions(),
  )

  const { mutateAsync: uninstallPlugin } = useMutation(
    consoleQuery.workspaces.current.plugin.uninstall.post.mutationOptions({
      // The failed step shows the reason itself.
      meta: { errorToast: false },
    }),
  )

  const { canReplaceWithPackage } = usePluginAccess()
  const { check, stop } = checkTaskStatus()

  const handleCancel = () => {
    stop()
    onCancel()
  }

  const { handleInstallTaskStart } = usePluginTaskList(payload.category)
  const handleInstall = async () => {
    if (isInstalling) return
    setIsInstalling(true)
    onStartToInstall?.()

    try {
      if (hasInstalled) {
        // Replacing an installed package keeps its credentials for the new version.
        await uninstallPlugin({
          body: {
            plugin_installation_id: installedInfoPayload.installedId,
            preserve_credentials: true,
          },
        })
      }

      const response = await installPackageFromLocal({
        body: { plugin_unique_identifiers: [uniqueIdentifier] },
      })
      const { all_installed, task_id } = response
      handleInstallTaskStart(response, { identifier: uniqueIdentifier, declaration: payload })
      const taskId = task_id
      const isInstalled = all_installed

      if (isInstalled) {
        onInstalled()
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
    if (!currentVersion) return true
    return isEqualOrLaterThanVersion(currentVersion, payload.meta.minimum_dify_version ?? '0.0.0')
  }, [currentVersion, payload.meta.minimum_dify_version])

  return (
    <>
      <div className="flex flex-col items-start justify-center gap-2 self-stretch px-6 py-3">
        <div className="system-md-regular text-text-secondary">
          <p>{t(($) => $[`${i18nPrefix}.readyToInstall`], { ns: 'plugin' })}</p>
          <p>
            <Trans
              i18nKey={($) => $[`${i18nPrefix}.fromTrustSource`]}
              ns="plugin"
              components={{ trustSource: <span className="system-md-semibold" /> }}
            />
          </p>
          {!isDifyVersionCompatible && (
            <p className="flex items-center gap-1 system-md-regular text-text-warning">
              {t(($) => $.difyVersionNotCompatible, {
                ns: 'plugin',
                minimalDifyVersion: payload.meta.minimum_dify_version ?? '0.0.0',
              })}
            </p>
          )}
        </div>
        <div className="flex flex-wrap content-start items-start gap-1 self-stretch rounded-2xl bg-background-section-burn p-2">
          <Card
            className="w-full"
            payload={pluginManifestToCardPluginProps(payload)}
            titleLeft={
              !isLoading && (
                <Version
                  hasInstalled={hasInstalled}
                  installedVersion={installedVersion}
                  toInstallVersion={toInstallVersion}
                />
              )
            }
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
          disabled={isInstalling || isLoading || (hasInstalled && !canReplaceWithPackage)}
          onClick={handleInstall}
        >
          {isInstalling && (
            <span aria-hidden="true" className="i-ri-loader-2-line size-4 animate-spin-slow" />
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
