'use client'
import type { ComponentProps } from 'react'
import type { Plugin, VersionProps } from '../../../types'
import { memo } from 'react'
import Loading from '../../base/loading'
import LoadedItem from './loaded-item'

type Props = {
  value: ComponentProps<typeof LoadedItem>['value']
  payload?: Plugin
  version: string
  versionInfo: VersionProps
}

const MarketPlaceItem = ({ value, payload, version, versionInfo }: Props) => {
  if (!payload) return <Loading />
  return (
    <LoadedItem
      value={value}
      payload={{ ...payload, version }}
      isFromMarketPlace
      versionInfo={versionInfo}
    />
  )
}

export default memo(MarketPlaceItem)
