'use client'
import type { FC } from 'react'
import type { MetaData } from '../types'
import type { PluginCategoryEnum, UpdatePluginPayload } from '@/app/components/plugins/types'
import {
  createDialogHandle,
  Dialog,
  DialogContent,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQueryClient } from '@tanstack/react-query'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { useInvalidateInstalledPluginList } from '@/service/use-plugins'
import PluginInfoContent from '../plugin-page/plugin-info'
import {
  beginGitHubPluginIntent,
  checkGitHubPluginUpdate,
} from '../update-plugin/check-github-update'

const i18nPrefix = 'action'

type Props = Readonly<{
  author: string
  pluginUniqueIdentifier: string
  pluginName: string
  category: PluginCategoryEnum
  isShowFetchNewVersion: boolean
  isShowInfo: boolean
  isShowDelete: boolean
  onDelete?: () => void
  meta?: MetaData
}>
const Action: FC<Props> = ({
  author,
  pluginUniqueIdentifier,
  pluginName,
  category,
  isShowFetchNewVersion,
  isShowInfo,
  isShowDelete,
  onDelete,
  meta,
}) => {
  const { t } = useTranslation(['common', 'plugin'])
  const [githubDialog] = useState(() => createDialogHandle<UpdatePluginPayload>())
  const invalidateInstalledPluginList = useInvalidateInstalledPluginList()

  const queryClient = useQueryClient()
  const handleFetchNewVersion = async () => {
    const update = await checkGitHubPluginUpdate(
      {
        meta,
        plugin_unique_identifier: pluginUniqueIdentifier,
        declaration: { author, category, name: pluginName },
      },
      beginGitHubPluginIntent(queryClient),
    )
    if (update) githubDialog.openWithPayload(update)
  }

  return (
    <div className="flex space-x-1">
      {isShowFetchNewVersion && (
        <GitHubInstallDialog
          handle={githubDialog}
          onUpdated={() => invalidateInstalledPluginList(category)}
        />
      )}
      {/* Only plugin installed from GitHub need to check if it's the new version  */}
      {isShowFetchNewVersion && (
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                aria-label={t(($) => $[`${i18nPrefix}.checkForUpdates`], { ns: 'plugin' })}
                onClick={handleFetchNewVersion}
              >
                <span aria-hidden className="i-ri-loop-left-line size-4 text-text-tertiary" />
              </IconButton>
            }
          />
          <TooltipContent>
            {t(($) => $[`${i18nPrefix}.checkForUpdates`], { ns: 'plugin' })}
          </TooltipContent>
        </Tooltip>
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
export default React.memo(Action)
