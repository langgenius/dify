'use client'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { AUTO_UPDATE_MODE } from './types'

type Props = {
  updateMode: AUTO_UPDATE_MODE
}

const NoPluginSelected = ({ updateMode }: Props) => {
  const { t } = useTranslation(['plugin'])
  const text = `${t(($) => $[`autoUpdate.upgradeModePlaceholder.${updateMode === AUTO_UPDATE_MODE.partial ? 'partial' : 'exclude'}`], { ns: 'plugin' })}`
  return <div className="text-center system-xs-regular text-text-tertiary">{text}</div>
}
export default memo(NoPluginSelected)
