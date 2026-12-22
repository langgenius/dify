'use client'

import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { PluginCategoryEnum, UpdatePluginPayload } from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useQueryClient } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import InstallFromLocalPackage from '@/app/components/plugins/install-plugin/install-from-local-package'
import { beginGitHubPluginIntent } from '@/app/components/plugins/update-plugin/check-github-update'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'
import {
  GithubInstallSourceIcon,
  LocalPackageInstallSourceIcon,
  MarketplaceInstallSourceIcon,
} from './install-source-icons'
import { usePluginInstallSources } from './install-sources'
import { PluginUpgradeBadge } from './plugin-upgrade-badge'

type Props = {
  disabled?: boolean
  onSwitchToMarketplaceTab: () => void
  popupAlign?: 'start' | 'end'
  popupClassName?: string
  rootClassName?: string
  triggerClassName?: string
  triggerLabel?: string
  triggerVariant?: ButtonProps['variant']
  installContextCategory?: PluginCategoryEnum
  showTriggerArrow?: boolean
}

const sourceIcons = {
  marketplace: MarketplaceInstallSourceIcon,
  github: GithubInstallSourceIcon,
  local: LocalPackageInstallSourceIcon,
}

const InstallPluginMenu = ({
  disabled = false,
  onSwitchToMarketplaceTab,
  popupAlign = 'start',
  popupClassName,
  rootClassName,
  triggerClassName,
  triggerLabel,
  triggerVariant,
  installContextCategory,
  showTriggerArrow = true,
}: Props) => {
  const { t } = useTranslation(['plugin'])
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const queryClient = useQueryClient()
  const [githubDialog] = useState(() => createDialogHandle<UpdatePluginPayload>())
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [retainedFile, setRetainedFile] = useState<File | null>(null)
  if (selectedFile && selectedFile !== retainedFile) setRetainedFile(selectedFile)
  const buttonLabel = triggerLabel ?? t(($) => $.installPlugin, { ns: 'plugin' })
  const { sources, canInstallLocal, openPricing } = usePluginInstallSources()
  if (sources.length === 0) return null

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null
    event.target.value = ''
    if (disabled || !canInstallLocal) return

    if (file) {
      setSelectedFile(file)
      setIsMenuOpen(false)
    }
  }

  const handleCloseLocalInstaller = () => {
    setSelectedFile(null)
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const handleInstallMethodSelect = ({ action, requiresUpgrade }: (typeof sources)[number]) => {
    if (disabled) return
    if (requiresUpgrade) {
      openPricing()
      return
    }

    beginGitHubPluginIntent(queryClient)
    if (action === 'local') {
      fileInputRef.current?.click()
      return
    }

    if (action === 'marketplace') {
      onSwitchToMarketplaceTab()
      return
    }

    githubDialog.open(null)
  }

  return (
    <>
      <Menu
        open={!disabled && isMenuOpen}
        onOpenChange={(open) => setIsMenuOpen(disabled ? false : open)}
        modal={false}
      >
        <div className={cn('relative', rootClassName)}>
          <input
            type="file"
            ref={fileInputRef}
            disabled={disabled || !canInstallLocal}
            style={{ display: 'none' }}
            onChange={handleFileChange}
            accept={SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS}
          />
          <MenuTrigger
            render={
              <Button
                variant={triggerVariant}
                disabled={disabled}
                title={buttonLabel}
                className={cn(
                  !triggerClassName && 'size-full p-2',
                  'data-popup-open:bg-state-base-hover',
                  triggerClassName,
                )}
              >
                <span aria-hidden="true" className="i-ri-add-circle-fill size-4 shrink-0" />
                <span className={cn(!showTriggerArrow && 'min-w-0 flex-1 text-start')}>
                  {buttonLabel}
                </span>
                {showTriggerArrow && (
                  <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4" />
                )}
              </Button>
            }
          />
          <MenuContent
            align={popupAlign}
            className={cn(
              'w-50 pb-2',
              popupClassName,
              sources.some((source) => source.requiresUpgrade) && 'w-max min-w-60',
            )}
          >
            <MenuGroup>
              <MenuGroupLabel>{t(($) => $.installFrom, { ns: 'plugin' })}</MenuGroupLabel>
              {sources.map((source) => {
                const Icon = sourceIcons[source.action]
                return (
                  <MenuItem key={source.action} onClick={() => handleInstallMethodSelect(source)}>
                    <Icon />
                    <span className="grow px-1 system-md-regular text-text-secondary">
                      {source.text}
                    </span>
                    {source.requiresUpgrade && <PluginUpgradeBadge />}
                  </MenuItem>
                )
              })}
            </MenuGroup>
          </MenuContent>
        </div>
      </Menu>
      <GitHubInstallDialog handle={githubDialog} installContextCategory={installContextCategory} />
      {retainedFile && (
        <InstallFromLocalPackage
          open={Boolean(selectedFile)}
          file={retainedFile}
          installContextCategory={installContextCategory}
          onClose={handleCloseLocalInstaller}
          onSuccess={noop}
        />
      )}
    </>
  )
}

export default InstallPluginMenu
