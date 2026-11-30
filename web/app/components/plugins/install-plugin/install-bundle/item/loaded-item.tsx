'use client'
import type { CheckboxProps } from '@langgenius/dify-ui/checkbox'
import type { FC } from 'react'
import type { Plugin, VersionProps } from '../../../types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import * as React from 'react'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import Card from '../../../card'
import useGetIcon from '../../base/use-get-icon'
import Version from '../../base/version'
import usePluginInstallLimit from '../../hooks/use-install-plugin-limit'

type Props = Readonly<{
  value: NonNullable<CheckboxProps['value']>
  payload: Plugin
  isFromMarketPlace?: boolean
  versionInfo: VersionProps
}>

const LoadedItem: FC<Props> = ({
  value,
  payload,
  isFromMarketPlace,
  versionInfo: particleVersionInfo,
}) => {
  const { getIconUrl } = useGetIcon()
  const versionInfo = {
    ...particleVersionInfo,
    toInstallVersion: payload.version,
  }
  const { canInstall } = usePluginInstallLimit(payload)
  return (
    <div className="flex items-center space-x-2">
      <Checkbox
        value={value}
        disabled={!canInstall}
        className="shrink-0"
        aria-label={payload.name}
      />
      <Card
        className="grow"
        payload={{
          ...payload,
          icon: isFromMarketPlace
            ? getMarketplacePluginIconUrl(`${payload.org}/${payload.name}`)
            : getIconUrl(payload.icon),
        }}
        titleLeft={payload.version ? <Version {...versionInfo} /> : null}
        limitedInstall={!canInstall}
      />
    </div>
  )
}

export default React.memo(LoadedItem)
