'use client'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'

const I18N_PREFIX = 'stepOne.website'

type Props = {
  className?: string
  children: ReactNode
  controlFoldOptions?: number
}

const OptionsWrap = ({ className = '', children, controlFoldOptions }: Props) => {
  const { t } = useTranslation(['datasetCreation'])

  const [fold, setFold] = useState(Boolean(controlFoldOptions))
  const [prevControlFoldOptions, setPrevControlFoldOptions] = useState(controlFoldOptions)
  if (prevControlFoldOptions !== controlFoldOptions) {
    setPrevControlFoldOptions(controlFoldOptions)
    if (controlFoldOptions) setFold(true)
  }
  return (
    <div className={cn(className, !fold ? 'mb-0' : 'mb-3')}>
      <button
        type="button"
        className="flex h-6.5 w-full items-center gap-x-1 py-1 text-start select-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={() => setFold((prev) => !prev)}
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
export default memo(OptionsWrap)
