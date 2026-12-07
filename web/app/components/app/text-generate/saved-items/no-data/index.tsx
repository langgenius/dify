'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

type INoDataProps = {
  onStartCreateContent: () => void
}

const NoData: FC<INoDataProps> = ({ onStartCreateContent }) => {
  const { t } = useTranslation(['share'])

  return (
    <div className="rounded-xl bg-background-section-burn p-6">
      <div className="flex h-10 w-10 items-center justify-center rounded-[10px] border-[0.5px] border-components-card-border bg-components-card-bg-alt shadow-lg backdrop-blur-xs">
        <span aria-hidden="true" className="i-ri-bookmark-3-line size-4 text-text-accent" />
      </div>
      <div className="mt-3">
        <span className="system-xl-semibold text-text-secondary">
          {t(($) => $['generation.savedNoData.title'], { ns: 'share' })}
        </span>
      </div>
      <div className="mt-1 system-sm-regular text-text-tertiary">
        {t(($) => $['generation.savedNoData.description'], { ns: 'share' })}
      </div>
      <Button variant="primary" className="mt-3" onClick={onStartCreateContent}>
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        <span>{t(($) => $['generation.savedNoData.startCreateContent'], { ns: 'share' })}</span>
      </Button>
    </div>
  )
}

export default React.memo(NoData)
