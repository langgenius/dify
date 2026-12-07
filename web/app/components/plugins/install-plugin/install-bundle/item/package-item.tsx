'use client'
import type { ComponentProps, FC } from 'react'
import type { PackageDependency, VersionProps } from '../../../types'
import { memo } from 'react'
import LoadingError from '../../base/loading-error'
import { pluginManifestToCardPluginProps } from '../../utils'
import LoadedItem from './loaded-item'

type Props = Readonly<{
  value: ComponentProps<typeof LoadedItem>['value']
  payload: PackageDependency
  isFromMarketPlace?: boolean
  versionInfo: VersionProps
}>

const PackageItem: FC<Props> = ({ payload, value, isFromMarketPlace, versionInfo }) => {
  if (!payload.value?.manifest) return <LoadingError />

  const plugin = pluginManifestToCardPluginProps(payload.value.manifest)
  return (
    <LoadedItem
      payload={{ ...plugin, from: payload.type }}
      value={value}
      isFromMarketPlace={isFromMarketPlace}
      versionInfo={versionInfo}
    />
  )
}

export default memo(PackageItem)
