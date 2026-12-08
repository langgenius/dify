'use client'
import type { MouseEvent } from 'react'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type Props = {
  className?: string
  onClick: (e: MouseEvent) => void
}

const Remove = ({ onClick }: Props) => {
  const { t } = useTranslation(['common'])
  return (
    <IconButton
      aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
      size="lg"
      tone="destructive"
      className="shrink-0"
      onClick={onClick}
    >
      <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
    </IconButton>
  )
}
export default memo(Remove)
