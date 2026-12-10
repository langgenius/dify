'use client'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type Props = {
  isGeneralMode: boolean
  isQAMode: boolean
}

const ChunkingModeLabel = ({ isGeneralMode, isQAMode }: Props) => {
  const { t } = useTranslation(['dataset'])
  const iconClassName = isGeneralMode
    ? 'i-custom-vender-knowledge-general-chunk'
    : 'i-custom-vender-knowledge-parent-child-chunk'
  const generalSuffix = isQAMode ? ' · QA' : ''

  return (
    <Badge>
      <span aria-hidden="true" className={cn(iconClassName, 'size-3')} />
      {isGeneralMode
        ? `${t(($) => $['chunkingMode.general'], { ns: 'dataset' })}${generalSuffix}`
        : t(($) => $['chunkingMode.parentChild'], { ns: 'dataset' })}
    </Badge>
  )
}
export default memo(ChunkingModeLabel)
