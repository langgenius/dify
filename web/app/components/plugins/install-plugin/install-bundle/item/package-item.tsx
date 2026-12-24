import type { ComponentProps } from 'react'
import type { PackageDependency, VersionProps } from '../../../types'
import { memo } from 'react'
import LoadingError from '../../base/loading-error'
import { pluginManifestToCardPluginProps } from '../../utils'
import LoadedItem from './loaded-item'

type Props = {
  value: ComponentProps<typeof LoadedItem>['value']
  canInstall: boolean
  payload: PackageDependency
  isFromMarketPlace?: boolean
  versionInfo: VersionProps
}

const PackageItem = ({ payload, value, canInstall, isFromMarketPlace, versionInfo }: Props) => {
  if (!payload.value?.manifest) return <LoadingError />

  const plugin = pluginManifestToCardPluginProps(payload.value.manifest)
  return (
    <LoadedItem
      payload={{ ...plugin, from: payload.type }}
      value={value}
      canInstall={canInstall}
      isFromMarketPlace={isFromMarketPlace}
      versionInfo={versionInfo}
    />
  )
}

export default memo(PackageItem)
