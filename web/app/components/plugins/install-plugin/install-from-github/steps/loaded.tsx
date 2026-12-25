import type { Plugin, PluginDeclaration, UpdateFromGitHubPayload } from '../../../types'
import { Button } from '@langgenius/dify-ui/button'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { consoleClient, consoleQuery } from '@/service/console'
import { getRequestErrorMessage } from '@/service/http-error'
import { installedPluginOfPackageQueryOptions } from '@/service/plugin-list-queries'
import { usePluginTaskList } from '@/service/use-plugins'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import Card from '../../../card'
import { TaskStatus } from '../../../types'
import checkTaskStatus from '../../base/check-task-status'
import Version from '../../base/version'
import { parseGitHubUrl, pluginManifestToCardPluginProps } from '../../utils'

type LoadedProps = {
  updatePayload?: UpdateFromGitHubPayload
  uniqueIdentifier: string
  payload: PluginDeclaration | Plugin
  repoUrl: string
  selectedVersion: string
  selectedPackage: string
  onBack: () => void
  onStartToInstall?: () => void
  onInstalled: (notRefresh?: boolean) => void | Promise<void>
  onFailed: (message?: string) => void
}

const i18nPrefix = 'installModal'

const Loaded = ({
  updatePayload,
  uniqueIdentifier,
  payload,
  repoUrl,
  selectedVersion,
  selectedPackage,
  onBack,
  onStartToInstall,
  onInstalled,
  onFailed,
}: LoadedProps) => {
  const { t } = useTranslation(['plugin'])
  const installButtonLabelId = useId()
  const toInstallVersion = payload.version
  const { data: installedPlugin, isLoading } = useQuery(
    installedPluginOfPackageQueryOptions(uniqueIdentifier),
  )
  const installedVersion = installedPlugin?.declaration.version
  const installedUniqueIdentifier = installedPlugin?.plugin_unique_identifier
  const hasInstalled = !!installedPlugin

  const [isInstalling, setIsInstalling] = useState(false)
  const { mutateAsync: installPackageFromGitHub } = useMutation(
    consoleQuery.workspaces.current.plugin.install.github.post.mutationOptions(),
  )
  const { handleInstallTaskStart } = usePluginTaskList(payload.category)
  const { check } = checkTaskStatus()
  const { canUpdateFromGitHub } = usePluginAccess()

  const notifyInstalled = useEffectEvent(() => {
    void onInstalled()
  })

  useEffect(() => {
    // An installation that is running reports its own end.
    if (!isInstalling && hasInstalled && uniqueIdentifier === installedUniqueIdentifier)
      notifyInstalled()
  }, [hasInstalled, isInstalling, uniqueIdentifier, installedUniqueIdentifier])

  const handleInstall = async () => {
    if (isInstalling) return
    setIsInstalling(true)
    onStartToInstall?.()

    return await runWithCleanup(
      async () => {
        try {
          const { owner, repo } = parseGitHubUrl(repoUrl)
          const originalIdentifier = updatePayload
            ? updatePayload.originalPackageInfo.id
            : hasInstalled
              ? installedPlugin.plugin_unique_identifier
              : undefined
          const response = originalIdentifier
            ? await consoleClient.workspaces.current.plugin.upgrade.github.post({
                body: {
                  repo: `${owner}/${repo}`,
                  version: selectedVersion,
                  package: selectedPackage,
                  original_plugin_unique_identifier: originalIdentifier,
                  new_plugin_unique_identifier: uniqueIdentifier,
                },
              })
            : await installPackageFromGitHub({
                body: {
                  repo: `${owner}/${repo}`,
                  version: selectedVersion,
                  package: selectedPackage,
                  plugin_unique_identifier: uniqueIdentifier,
                },
              })
          handleInstallTaskStart(response, { identifier: uniqueIdentifier, declaration: payload })
          const { all_installed: isInstalled, task_id: taskId } = response
          if (isInstalled) {
            await onInstalled()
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
          await onInstalled(true)
        } catch (e) {
          if (typeof e === 'string') {
            onFailed(e)
            return
          }
          onFailed(getRequestErrorMessage(e))
        }
      },
      () => {
        setIsInstalling(false)
      },
    )
  }

  return (
    <>
      <div className="system-md-regular text-text-secondary">
        <p>{t(($) => $[`${i18nPrefix}.readyToInstall`], { ns: 'plugin' })}</p>
      </div>
      <div className="flex flex-wrap content-start items-start gap-1 self-stretch rounded-2xl bg-background-section-burn p-2">
        <Card
          className="w-full"
          payload={pluginManifestToCardPluginProps(payload as PluginDeclaration)}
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
      <div className="mt-4 flex items-center justify-end gap-2 self-stretch">
        {!isInstalling && (
          <Button variant="secondary" className="min-w-18" onClick={onBack}>
            {t(($) => $['installModal.back'], { ns: 'plugin' })}
          </Button>
        )}
        <Button
          variant="primary"
          className="min-w-18"
          onClick={handleInstall}
          disabled={isLoading || ((!!updatePayload || hasInstalled) && !canUpdateFromGitHub)}
          loading={isInstalling}
          aria-labelledby={installButtonLabelId}
        >
          <span id={installButtonLabelId}>
            {t(($) => $[`${i18nPrefix}.${isInstalling ? 'installing' : 'install'}`], {
              ns: 'plugin',
            })}
          </span>
        </Button>
      </div>
    </>
  )
}

export default Loaded
