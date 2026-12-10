'use client'
import type { Dependency, InstallStatusResponse } from '../../../types'
import type { InstallBundleCompleteCallback } from '../index'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { memo, useCallback, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCanInstallPluginFromMarketplace } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { useInstallOrUpdate, usePluginTaskList } from '@/service/use-plugins'
import { TaskStatus } from '../../../types'
import checkTaskStatus from '../../base/check-task-status'
import useRefreshPluginList from '../../hooks/use-refresh-plugin-list'
import { getPluginKey, useInstallMultiState } from './hooks/use-install-multi-state'
import InstallMulti from './install-multi'

const i18nPrefix = 'installModal'

type Props = {
  allPlugins: Dependency[]
  onStartToInstall?: () => void
  onInstalled: InstallBundleCompleteCallback
  onCancel: () => void
  isFromMarketPlace?: boolean
  isHideButton?: boolean
}

const Install = ({
  allPlugins,
  onStartToInstall,
  onInstalled,
  onCancel,
  isFromMarketPlace,
  isHideButton,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin'])
  const summaryId = useId()
  const { refreshPluginList } = useRefreshPluginList()
  const {
    plugins,
    errorIndexes,
    handleGitHubPluginFetched,
    handleGitHubPluginFetchError,
    getVersionInfo,
    installableIndexes,
    installedInfo,
  } = useInstallMultiState({ allPlugins, isFromMarketPlace })
  const canInstall = installedInfo !== undefined
  const installableKeys = installableIndexes.map(String)
  const [selection, setSelection] = useState<string[]>()
  const selectedKeys = canInstall
    ? (selection?.filter((key) => installableKeys.includes(key)) ?? installableKeys)
    : []
  const selectedIndexes = installableIndexes.filter((index) => selectedKeys.includes(String(index)))
  const selectedPlugins = selectedIndexes.flatMap((index) => plugins[index] ?? [])
  const selectedPluginsNum = selectedPlugins.length

  const { check, stop } = checkTaskStatus()

  const handleCancel = useCallback(() => {
    stop()
    onCancel()
  }, [onCancel, stop])

  const { invalidatePluginTasks } = usePluginTaskList()
  const getSelectedVersionInfo = useCallback(() => {
    return selectedPlugins.map((plugin) => {
      const pluginDetail = installedInfo?.[getPluginKey(plugin)]
      return {
        hasInstalled: !!pluginDetail,
        installedVersion: pluginDetail?.installedVersion,
        toInstallVersion: plugin.version,
      }
    })
  }, [installedInfo, selectedPlugins])

  // Install from marketplace and github
  const { mutate: installOrUpdate, isPending: isInstalling } = useInstallOrUpdate({
    onSuccess: (res: InstallStatusResponse[]) => {
      void (async () => {
        const isAllSettled = res.every(
          (r) => r.status === TaskStatus.success || r.status === TaskStatus.failed,
        )
        // if all settled, return the install status
        if (isAllSettled) {
          onInstalled(
            selectedPlugins,
            res.map((r, i) => {
              return {
                success: r.status === TaskStatus.success,
                isFromMarketPlace: allPlugins[selectedIndexes[i]!]!.type === 'marketplace',
              }
            }),
            getSelectedVersionInfo(),
          )
          const hasInstallSuccess = res.some((r) => r.status === TaskStatus.success)
          if (hasInstallSuccess) {
            refreshPluginList(undefined, true)
          }
          return
        }
        // if not all settled, keep checking the status of the plugins
        void invalidatePluginTasks()
        const installStatus = await Promise.all(
          res.map(async (item, index) => {
            if (item.status !== TaskStatus.running) {
              return {
                success: item.status === TaskStatus.success,
                isFromMarketPlace: allPlugins[selectedIndexes[index]!]!.type === 'marketplace',
              }
            }
            const { status } = await check({
              taskId: item.taskId,
              pluginUniqueIdentifier: item.uniqueIdentifier,
            })
            return {
              success: status === TaskStatus.success,
              isFromMarketPlace: allPlugins[selectedIndexes[index]!]!.type === 'marketplace',
            }
          }),
        )
        onInstalled(selectedPlugins, installStatus, getSelectedVersionInfo())
      })()
    },
  })
  const handleInstall = () => {
    if (!installedInfo) return
    onStartToInstall?.()
    installOrUpdate({
      payload: selectedIndexes.map((index) => allPlugins[index]!),
      plugin: selectedPlugins,
      installedInfo,
    })
  }
  const { canInstallPluginFromMarketplace } = useCanInstallPluginFromMarketplace()
  return (
    <CheckboxGroup
      aria-labelledby={summaryId}
      className="flex min-h-0 flex-1 flex-col self-stretch overflow-hidden"
      value={selectedKeys}
      onValueChange={setSelection}
      allValues={installableKeys}
      disabled={!canInstall || isInstalling}
    >
      <div className="flex min-h-0 flex-1 flex-col items-start justify-center gap-4 self-stretch overflow-hidden px-6 py-3">
        <div className="system-md-regular text-text-secondary">
          <p id={summaryId}>
            {t(
              ($) =>
                $[
                  `${i18nPrefix}.${selectedPluginsNum > 1 ? 'readyToInstallPackages' : 'readyToInstallPackage'}`
                ],
              { ns: 'plugin', num: selectedPluginsNum },
            )}
          </p>
        </div>
        <div className="flex min-h-0 w-full flex-1 flex-col gap-1 overflow-y-auto rounded-2xl bg-background-section-burn p-2">
          <InstallMulti
            allPlugins={allPlugins}
            plugins={plugins}
            errorIndexes={errorIndexes}
            getVersionInfo={getVersionInfo}
            onGitHubPluginFetched={handleGitHubPluginFetched}
            onGitHubPluginFetchError={handleGitHubPluginFetchError}
            isFromMarketPlace={isFromMarketPlace}
          />
        </div>
      </div>
      {/* Action Buttons */}
      {!isHideButton && (
        <div className="flex items-center justify-between gap-2 self-stretch p-6 pt-5">
          <div className="px-2">
            {canInstall && (
              <label className="flex cursor-pointer items-center gap-x-2">
                <Checkbox
                  parent={installableKeys.length > 0}
                  checked={installableKeys.length === 0 ? false : undefined}
                  disabled={installableKeys.length === 0}
                />
                <span className="system-sm-medium text-text-secondary">
                  {installableKeys.length > 0 && selectedKeys.length === installableKeys.length
                    ? t(($) => $['operation.deSelectAll'], { ns: 'common' })
                    : t(($) => $['operation.selectAll'], { ns: 'common' })}
                </span>
              </label>
            )}
          </div>
          <div className="flex items-center justify-end gap-2 self-stretch">
            {!canInstall && (
              <Button variant="secondary" className="min-w-18" onClick={handleCancel}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </Button>
            )}
            <Button
              variant="primary"
              className="flex min-w-18"
              disabled={
                !canInstall ||
                isInstalling ||
                selectedPlugins.length === 0 ||
                !canInstallPluginFromMarketplace
              }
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
        </div>
      )}
    </CheckboxGroup>
  )
}
export default memo(Install)
