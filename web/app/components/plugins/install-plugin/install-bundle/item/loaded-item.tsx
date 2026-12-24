import type { CheckboxProps } from '@langgenius/dify-ui/checkbox'
import type { Plugin, VersionProps } from '../../../types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { memo } from 'react'
import Card from '../../../card'
import useGetIcon from '../../base/use-get-icon'
import Version from '../../base/version'
import { getMarketplaceReleaseIcons } from '../../utils'

type Props = {
  value: NonNullable<CheckboxProps['value']>
  /** Whether the member may install it, or update the version that is installed. */
  canInstall: boolean
  payload: Plugin
  isFromMarketPlace?: boolean
  versionInfo: VersionProps
}

const LoadedItem = ({
  value,
  canInstall,
  payload,
  isFromMarketPlace,
  versionInfo: particleVersionInfo,
}: Props) => {
  const { getIconUrl } = useGetIcon()
  const icons = isFromMarketPlace
    ? getMarketplaceReleaseIcons(payload)
    : { icon: getIconUrl(payload.icon), icon_dark: payload.icon_dark }
  const versionInfo = {
    ...particleVersionInfo,
    toInstallVersion: payload.version,
  }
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
        payload={{ ...payload, ...icons }}
        titleLeft={payload.version ? <Version {...versionInfo} /> : null}
        limitedInstall={!canInstall}
      />
    </div>
  )
}

export default memo(LoadedItem)
