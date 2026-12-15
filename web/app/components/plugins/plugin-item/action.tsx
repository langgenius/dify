'use client'
import type { MetaData, PluginCategoryEnum } from '../types'
import type { GitHubPlugin } from '../update-plugin/check-github-update'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQueryClient } from '@tanstack/react-query'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import PluginInfoContent from '../plugin-page/plugin-info'
import { PluginUpgradeBadge } from '../plugin-page/plugin-upgrade-badge'
import { useGitHubPluginUpdate } from '../update-plugin/use-github-plugin-update'

const i18nPrefix = 'action'

type Props = {
  author: string
  pluginUniqueIdentifier: string
  pluginName: string
  category: PluginCategoryEnum
  isShowFetchNewVersion: boolean
  isShowInfo: boolean
  isShowDelete: boolean
  onDelete?: () => void
  meta?: MetaData
}

function GitHubUpdateAction({ plugin }: { plugin: GitHubPlugin }) {
  const { t } = useTranslation(['plugin'])
  const queryClient = useQueryClient()
  const { githubDialog, checkUpdate, showCheckVersion, requiresUpgrade } = useGitHubPluginUpdate()
  if (!showCheckVersion) return null

  const label = t(($) => $['action.checkForUpdates'], { ns: 'plugin' })
  const icon = <span aria-hidden className="i-ri-loop-left-line size-4 text-text-tertiary" />

  return (
    <>
      {githubDialog && (
        <GitHubInstallDialog
          handle={githubDialog}
          onUpdated={() => invalidateInstalledPluginList(queryClient, plugin.declaration.category)}
        />
      )}
      <Tooltip>
        <TooltipTrigger
          onClick={() => checkUpdate(plugin)}
          render={
            requiresUpgrade ? (
              <Button variant="ghost" size="small" className="h-6 px-1">
                {icon}
                <span className="sr-only">{label}</span>
                <PluginUpgradeBadge />
              </Button>
            ) : (
              <IconButton aria-label={label}>{icon}</IconButton>
            )
          }
        />
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
    </>
  )
}

const Action = ({
  author,
  pluginUniqueIdentifier,
  pluginName,
  category,
  isShowFetchNewVersion,
  isShowInfo,
  isShowDelete,
  onDelete,
  meta,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin'])

  return (
    <div className="flex space-x-1">
      {isShowFetchNewVersion && (
        <GitHubUpdateAction
          plugin={{
            meta,
            plugin_unique_identifier: pluginUniqueIdentifier,
            declaration: { author, category, name: pluginName },
          }}
        />
      )}
      {isShowInfo && (
        <Dialog>
          <Tooltip>
            <TooltipTrigger
              render={
                <DialogTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $[`${i18nPrefix}.pluginInfo`], { ns: 'plugin' })}
                    >
                      <span
                        aria-hidden
                        className="i-ri-information-2-line size-4 text-text-tertiary"
                      />
                    </IconButton>
                  }
                />
              }
            />
            <TooltipContent>
              {t(($) => $[`${i18nPrefix}.pluginInfo`], { ns: 'plugin' })}
            </TooltipContent>
          </Tooltip>
          <DialogContent className="w-120">
            <PluginInfoContent
              repository={meta?.repo}
              release={meta?.version}
              packageName={meta?.package}
            />
          </DialogContent>
        </Dialog>
      )}
      {isShowDelete && (
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                aria-label={t(($) => $[`${i18nPrefix}.delete`], { ns: 'plugin' })}
                tone="destructive"
                onClick={onDelete}
              >
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
              </IconButton>
            }
          />
          <TooltipContent>{t(($) => $[`${i18nPrefix}.delete`], { ns: 'plugin' })}</TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}
export default memo(Action)
