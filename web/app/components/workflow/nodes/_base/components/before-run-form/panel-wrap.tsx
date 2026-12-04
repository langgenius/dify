'use client'
import type { FC } from 'react'
import { RiCloseLine } from '@remixicon/react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

const i18nPrefix = 'singleRun'

type Props = Readonly<{
  nodeName: string
  onHide: () => void
  children: React.ReactNode
}>

const PanelWrap: FC<Props> = ({ nodeName, onHide, children }) => {
  const { t } = useTranslation(['workflow', 'common'])
  return (
    <div className="absolute inset-0 z-10 rounded-2xl bg-background-overlay-alt">
      <div className="flex h-full flex-col rounded-2xl bg-components-panel-bg">
        <div className="flex h-8 shrink-0 items-center justify-between ps-4 pe-3 pt-3">
          <div className="truncate text-base font-semibold text-text-primary">
            {t(($) => $[`${i18nPrefix}.testRun`], { ns: 'workflow' })} {nodeName}
          </div>
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            className="ms-2 shrink-0 p-1 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => {
              onHide()
            }}
          >
            <RiCloseLine className="size-4 text-text-tertiary" />
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}
export default React.memo(PanelWrap)
