'use client'
import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type IAutomaticBtnProps = {
  onClick: () => void
}
const AutomaticBtn = ({ onClick }: IAutomaticBtnProps) => {
  const { t } = useTranslation(['appDebug'])

  return (
    <Button variant="secondary-accent" size="small" onClick={onClick}>
      <span aria-hidden="true" className="i-ri-sparkling-fill size-3.5" />
      <span>{t(($) => $['operation.automatic'], { ns: 'appDebug' })}</span>
    </Button>
  )
}
export default memo(AutomaticBtn)
