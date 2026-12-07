'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

type IAutomaticBtnProps = {
  onClick: () => void
}
const AutomaticBtn: FC<IAutomaticBtnProps> = ({ onClick }) => {
  const { t } = useTranslation(['appDebug'])

  return (
    <Button variant="secondary-accent" size="small" onClick={onClick}>
      <span aria-hidden="true" className="i-ri-sparkling-fill size-3.5" />
      <span>{t(($) => $['operation.automatic'], { ns: 'appDebug' })}</span>
    </Button>
  )
}
export default React.memo(AutomaticBtn)
