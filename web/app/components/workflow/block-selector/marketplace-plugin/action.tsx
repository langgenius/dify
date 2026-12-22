'use client'
import type { MenuProps } from '@langgenius/dify-ui/menu'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuLinkItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useMutation } from '@tanstack/react-query'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { useResolvedTheme } from '@/features/theme/hooks'
import { marketplaceQuery } from '@/service/marketplace'
import { downloadBlob } from '@/utils/download'

type Props = Required<Pick<MenuProps, 'open' | 'onOpenChange'>> & {
  marketplace: MarketplaceLinks
  author: string
  name: string
  version: string
}

function OperationMenu({ marketplace, open, onOpenChange, author, name, version }: Props) {
  const { t } = useTranslation(['common'])
  const theme = useResolvedTheme()

  const downloadMutation = useMutation(
    marketplaceQuery.downloadPlugin.mutationOptions({
      onSuccess: (blob) => {
        downloadBlob({ data: blob, fileName: `${author}-${name}_${version}.zip` })
      },
    }),
  )

  const handleDownload = () => {
    if (downloadMutation.isPending) return

    downloadMutation.mutate({
      params: {
        organization: author,
        pluginName: name,
        version,
      },
    })
  }

  return (
    <Menu open={open} onOpenChange={onOpenChange}>
      <MenuTrigger
        render={
          <IconButton
            variant="ghost"
            size="md"
            className="rounded-lg focus-visible:-outline-offset-2 data-popup-open:bg-state-base-hover"
            aria-label={t(($) => $['operation.more'], { ns: 'common' })}
          >
            <span
              aria-hidden
              className="i-ri-more-fill size-4 text-components-button-secondary-accent-text"
            />
          </IconButton>
        }
      />
      <MenuContent align="end" className="min-w-44">
        <MenuItem className="system-md-regular" onClick={handleDownload}>
          {t(($) => $['operation.download'], { ns: 'common' })}
        </MenuItem>
        <MenuLinkItem
          className="system-md-regular"
          href={marketplace.plugin({ org: author, name }, { theme })}
          target="_blank"
          rel="noopener noreferrer"
        >
          {t(($) => $['operation.viewDetails'], { ns: 'common' })}
        </MenuLinkItem>
      </MenuContent>
    </Menu>
  )
}

export default memo(OperationMenu)
