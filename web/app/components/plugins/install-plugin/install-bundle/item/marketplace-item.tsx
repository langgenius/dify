'use client'
import type { FC } from 'react'
import type { Plugin, VersionProps } from '../../../types'
import * as React from 'react'
import Loading from '../../base/loading'
import LoadedItem from './loaded-item'

type Props = Readonly<{
  value: React.ComponentProps<typeof LoadedItem>['value']
  payload?: Plugin
  version: string
  versionInfo: VersionProps
}>

const MarketPlaceItem: FC<Props> = ({ value, payload, version, versionInfo }) => {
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

export default React.memo(MarketPlaceItem)
