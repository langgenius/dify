'use client'
import type { FC, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { RiArrowDownSLine } from '@remixicon/react'
import * as React from 'react'
import { useState } from 'react'

type Props = Readonly<{
  className?: string
  title: ReactNode
  tooltip?: ReactNode
  isSubTitle?: boolean
  supportFold?: boolean
  children?: React.JSX.Element | string | null
  operations?: React.JSX.Element
  inline?: boolean
  required?: boolean
  warningDot?: boolean
}>

const Field: FC<Props> = ({
  className,
  title,
  isSubTitle,
  tooltip,
  children,
  operations,
  inline,
  supportFold,
  required,
  warningDot,
}) => {
  const titleId = React.useId()

  const [fold, setFold] = useState(true)

  const titleContent = (
    <span
      id={titleId}
      className={cn(
        'relative',
        isSubTitle
          ? 'system-xs-medium-uppercase text-text-tertiary'
          : 'system-sm-semibold-uppercase text-text-secondary',
      )}
    >
      {warningDot && (
        <span
          aria-hidden
          className="absolute -inset-s-2.25 top-1/2 size-1.25 -translate-y-1/2 rounded-full bg-text-warning-secondary"
        />
      )}
      {title}{' '}
      {required && (
        <span aria-hidden className="text-text-destructive">
          *
        </span>
      )}
    </span>
  )

  return (
    <div className={cn(className, inline && 'flex w-full items-center justify-between')}>
      <div className="relative flex items-center justify-between">
        <div className="flex h-6 items-center">
          {supportFold ? (
            <button
              type="button"
              aria-expanded={!fold}
              onClick={() => setFold((isFolded) => !isFolded)}
              className="flex h-6 items-center rounded-sm border-0 bg-transparent p-0 text-start after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            >
              {titleContent}
            </button>
          ) : (
            <div className="flex h-6 items-center">{titleContent}</div>
          )}
          {!!tooltip && (
            <Infotip>
              <InfotipTrigger aria-labelledby={titleId} className="relative z-1 ms-1" />
              <InfotipContent aria-labelledby={titleId}>{tooltip}</InfotipContent>
            </Infotip>
          )}
        </div>
        <div className="flex">
          {!!operations && <div className="relative z-1">{operations}</div>}
          {supportFold && (
            <RiArrowDownSLine
              aria-hidden
              className="size-4 text-text-tertiary transition-transform"
              style={{ transform: fold ? 'rotate(-90deg)' : 'rotate(0deg)' }}
            />
          )}
        </div>
      </div>
      {!!(children && (!supportFold || (supportFold && !fold))) && (
        <div className={cn(!inline && 'mt-1')}>{children}</div>
      )}
    </div>
  )
}
export default React.memo(Field)
