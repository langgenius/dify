'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'

const I18N_PREFIX = 'stepOne.website'

type Props = Readonly<{
  className?: string
  children: React.ReactNode
  controlFoldOptions?: number
}>

const OptionsWrap: FC<Props> = ({ className = '', children, controlFoldOptions }) => {
  const { t } = useTranslation(['datasetCreation'])

  const [fold, { toggle: foldToggle, setTrue: foldHide }] = useBoolean(false)

  useEffect(() => {
    if (controlFoldOptions) foldHide()
  }, [controlFoldOptions, foldHide])
  return (
    <div className={cn(className, !fold ? 'mb-0' : 'mb-3')}>
      <button
        type="button"
        className="flex h-6.5 w-full items-center gap-x-1 py-1 text-start select-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={foldToggle}
      >
        <div className="flex grow items-center">
          <span
            aria-hidden="true"
            className="me-1 i-ri-equalizer-2-line size-4 text-text-secondary"
          />
          <span className="text-[13px] leading-4 font-semibold text-text-secondary uppercase">
            {t(($) => $[`${I18N_PREFIX}.options`], { ns: 'datasetCreation' })}
          </span>
        </div>
        <span
          aria-hidden
          className={cn(
            'i-custom-vender-line-arrows-chevron-right h-3.5 w-3.5',
            cn(!fold && 'rotate-90', 'size-4 shrink-0 text-text-tertiary'),
          )}
        />
      </button>
      {!fold && <div className="mb-4">{children}</div>}
    </div>
  )
}
export default React.memo(OptionsWrap)
