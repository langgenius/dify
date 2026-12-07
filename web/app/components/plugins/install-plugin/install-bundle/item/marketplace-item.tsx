'use client'
import type { ComponentProps, FC } from 'react'
import type { Plugin, VersionProps } from '../../../types'
import { memo } from 'react'
import Loading from '../../base/loading'
import LoadedItem from './loaded-item'

type Props = Readonly<{
  value: ComponentProps<typeof LoadedItem>['value']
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

export default memo(MarketPlaceItem)
