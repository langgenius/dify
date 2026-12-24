import type { ComponentProps } from 'react'
import type { Plugin, VersionProps } from '../../../types'
import { memo } from 'react'
import Loading from '../../base/loading'
import LoadedItem from './loaded-item'

type Props = {
  value: ComponentProps<typeof LoadedItem>['value']
  canInstall: boolean
  payload?: Plugin
  version: string
  versionInfo: VersionProps
}

const MarketPlaceItem = ({ value, canInstall, payload, version, versionInfo }: Props) => {
  if (!payload) return <Loading />
  return (
    <LoadedItem
      value={value}
      canInstall={canInstall}
      payload={{ ...payload, version }}
      isFromMarketPlace
      versionInfo={versionInfo}
    />
  )
}

export default memo(MarketPlaceItem)
