import type { ChangeEvent } from 'react'
import type { PluginPageCategory } from '../category-marketplace'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { LocalPackageInstallDialog } from '@/app/components/plugins/install-plugin/install-from-local-package'
import { beginGitHubPluginIntent } from '@/app/components/plugins/update-plugin/check-github-update'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'
import Line from '../../marketplace/empty/line'
import { usePluginAccess } from '../../plugin-access'
import { usePluginInstallSources } from '../install-sources'
import { PluginUpgradeBadge } from '../plugin-upgrade-badge'

const sourceIcons = {
  github: 'i-custom-vender-solid-general-github',
  local: 'i-custom-vender-solid-files-file-zip',
}

type EmptyProps = {
  installContextCategory: PluginPageCategory
  isFiltering: boolean
}

const Empty = ({ installContextCategory, isFiltering }: EmptyProps) => {
  const { t } = useTranslation(['plugin'])
  const fileInputRef = useRef<HTMLInputElement>(null)
  const queryClient = useQueryClient()
  const [localPackageDialog] = useState(() => createDialogHandle<File>())
  const { canInstall } = usePluginAccess()
  const { sources, canInstallLocal, openPricing } = usePluginInstallSources()

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    // Otherwise choosing the same file again reports no change.
    event.target.value = ''
    if (file && canInstall && canInstallLocal) localPackageDialog.openWithPayload(file)
  }

  return (
    <div className="relative w-full grow bg-components-panel-bg">
      <div
        aria-hidden
        className="pointer-events-none absolute top-0 left-1/2 mx-auto box-border grid h-full w-full max-w-[1600px] -translate-x-1/2 grid-cols-2 content-start gap-2 overflow-hidden px-6"
      >
        {Array.from({ length: 20 }, (_, i) => (
          <div key={i} className="h-24 rounded-xl bg-components-card-bg" />
        ))}
      </div>
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-linear-to-b from-components-panel-bg-transparent to-components-panel-bg"
      />
      <div className="relative flex h-full items-center justify-center">
        <div className="flex h-full w-full items-center justify-center">
          <div className="flex flex-col items-center gap-y-3">
            <div className="flex flex-col items-center gap-y-3">
              <div className="relative flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-deep bg-components-card-bg shadow-xl shadow-shadow-shadow-5 backdrop-blur-md">
                <span
                  aria-hidden
                  className="i-custom-vender-other-group size-5 text-text-tertiary"
                />
                <Line className="absolute -inset-e-px top-1/2 -translate-y-1/2" />
                <Line className="absolute -inset-s-px top-1/2 -translate-y-1/2" />
                <Line className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 rotate-90" />
                <Line className="absolute top-full left-1/2 -translate-x-1/2 -translate-y-1/2 rotate-90" />
              </div>
              <div className="relative system-md-regular text-text-tertiary">
                {isFiltering
                  ? t(($) => $['list.notFound'], { ns: 'plugin' })
                  : t(($) => $['list.noInstalled'], { ns: 'plugin' })}
              </div>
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
        <LocalPackageInstallDialog
          handle={localPackageDialog}
          installContextCategory={installContextCategory}
        />
      </div>
    </div>
  )
}

export default Empty
