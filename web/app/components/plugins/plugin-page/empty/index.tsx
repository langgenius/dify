'use client'
import type { ChangeEvent } from 'react'
import type { PluginPageContentInset } from '../content-inset'
import type { PluginCategoryEnum } from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { memo, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import InstallFromLocalPackage from '@/app/components/plugins/install-plugin/install-from-local-package'
import { beginGitHubPluginIntent } from '@/app/components/plugins/update-plugin/check-github-update'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'
import { useInstalledPluginList } from '@/service/use-plugins'
import Line from '../../marketplace/empty/line'
import {
  pluginPageContentFrameClassNames,
  pluginPageContentInsetClassNames,
} from '../content-inset'
import { usePluginPageContext } from '../context'
import { usePluginInstallSources } from '../install-sources'
import { PluginUpgradeBadge } from '../plugin-upgrade-badge'

const sourceIcons = {
  marketplace: 'i-custom-vender-solid-mediaAndDevices-magic-box',
  github: 'i-custom-vender-solid-general-github',
  local: 'i-custom-vender-solid-files-file-zip',
}

type EmptyProps = {
  canInstall?: boolean
  contentInset?: PluginPageContentInset
  installContextCategory?: PluginCategoryEnum
  onSwitchToMarketplace?: () => void
}

const Empty = ({
  canInstall = true,
  contentInset = 'default',
  installContextCategory,
  onSwitchToMarketplace,
}: EmptyProps) => {
  const { t } = useTranslation(['plugin'])
  const fileInputRef = useRef<HTMLInputElement>(null)
  const queryClient = useQueryClient()
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [retainedFile, setRetainedFile] = useState<File | null>(null)
  if (selectedFile && selectedFile !== retainedFile) setRetainedFile(selectedFile)
  const { sources, canInstallLocal, openPricing } = usePluginInstallSources()
  const setActiveTab = usePluginPageContext((v) => v.setActiveTab)

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    if (!canInstall || !canInstallLocal) {
      setSelectedFile(null)
      return
    }

    const file = event.target.files?.[0]
    if (file) {
      setSelectedFile(file)
    }
  }
  const filters = usePluginPageContext((v) => v.filters)
  const { data: pluginList } = useInstalledPluginList()

  const text = useMemo(() => {
    if (pluginList?.plugins.length === 0) return t(($) => $['list.noInstalled'], { ns: 'plugin' })
    if (filters.categories.length > 0 || filters.tags.length > 0 || filters.searchQuery)
      return t(($) => $['list.notFound'], { ns: 'plugin' })
  }, [
    pluginList?.plugins.length,
    t,
    filters.categories.length,
    filters.tags.length,
    filters.searchQuery,
  ])

  const contentPaddingClassName = pluginPageContentInsetClassNames[contentInset]
  const contentFrameClassName = cn(
    pluginPageContentFrameClassNames[contentInset],
    contentPaddingClassName,
  )

  return (
    <div className="relative z-0 w-full grow bg-components-panel-bg">
      <div
        aria-hidden
        className={cn(
          'pointer-events-none absolute top-0 left-1/2 z-10 grid h-full -translate-x-1/2 grid-cols-2 content-start gap-2 overflow-hidden',
          contentFrameClassName,
        )}
      >
        {Array.from({ length: 20 }, (_, i) => (
          <div key={i} className="h-24 rounded-xl bg-components-card-bg" />
        ))}
      </div>
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 z-20 bg-linear-to-b from-components-panel-bg-transparent to-components-panel-bg"
      />
      <div className="relative z-30 flex h-full items-center justify-center">
        <div className="flex h-full w-full items-center justify-center">
          <div className="flex flex-col items-center gap-y-3">
            <div className="flex flex-col items-center gap-y-3">
              <div className="relative -z-10 flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-deep bg-components-card-bg shadow-xl shadow-shadow-shadow-5 backdrop-blur-md">
                <span
                  aria-hidden
                  className="i-custom-vender-other-group size-5 text-text-tertiary"
                />
                <Line className="absolute -inset-e-px top-1/2 -translate-y-1/2" />
                <Line className="absolute -inset-s-px top-1/2 -translate-y-1/2" />
                <Line className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 rotate-90" />
                <Line className="absolute top-full left-1/2 -translate-x-1/2 -translate-y-1/2 rotate-90" />
              </div>
              <div className="system-md-regular text-text-tertiary">{text}</div>
            </div>
            <div className="flex w-59 flex-col">
              <input
                type="file"
                ref={fileInputRef}
                disabled={!canInstall || !canInstallLocal}
                style={{ display: 'none' }}
                onChange={handleFileChange}
                accept={SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS}
              />
              <div className="flex w-full flex-col gap-y-1">
                {canInstall &&
                  sources.map(({ action, text, requiresUpgrade }) => {
                    const button = (
                      <Button
                        key={action}
                        variant="secondary"
                        className="h-8 w-full justify-start py-2 system-sm-medium"
                        onClick={() => {
                          if (requiresUpgrade) {
                            openPricing()
                            return
                          }
                          beginGitHubPluginIntent(queryClient)
                          if (action === 'local') fileInputRef.current?.click()
                          else if (action === 'marketplace')
                            onSwitchToMarketplace
                              ? onSwitchToMarketplace()
                              : setActiveTab('discover')
                        }}
                      >
                        <span
                          aria-hidden
                          className={cn(
                            sourceIcons[action],
                            'size-4 text-components-button-secondary-text',
                          )}
                        />
                        <span className="min-w-0 flex-1 truncate text-start" title={text}>
                          {text}
                        </span>
                        {requiresUpgrade && <PluginUpgradeBadge />}
                      </Button>
                    )
                    return action === 'github' && !requiresUpgrade ? (
                      <GitHubInstallDialog
                        key={action}
                        installContextCategory={installContextCategory}
                      >
                        <DialogTrigger render={button} />
                      </GitHubInstallDialog>
                    ) : (
                      button
                    )
                  })}
              </div>
            </div>
          </div>
        </div>
        {retainedFile && (
          <InstallFromLocalPackage
            open={Boolean(selectedFile)}
            file={retainedFile}
            installContextCategory={installContextCategory}
            onClose={() => setSelectedFile(null)}
            onSuccess={noop}
          />
        )}
      </div>
    </div>
  )
}

Empty.displayName = 'Empty'

export default memo(Empty)
