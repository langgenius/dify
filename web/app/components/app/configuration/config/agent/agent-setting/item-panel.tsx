'use client'
import type { FC, JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { memo, useId } from 'react'

type Props = Readonly<{
  className?: string
  icon: JSX.Element
  name: string
  description: string
  children: JSX.Element
}>

const ItemPanel: FC<Props> = ({ className, icon, name, description, children }) => {
  const titleId = useId()

  return (
    <div
      className={cn(
        className,
        'flex h-12 items-center justify-between rounded-lg bg-background-section-burn px-3',
      )}
    >
      <div className="flex items-center">
        {icon}
        <div id={titleId} className="ms-3 me-1 text-sm/6 font-semibold text-text-secondary">
          {name}
        </div>
        <Infotip>
          <InfotipTrigger aria-labelledby={titleId} />
          <InfotipContent aria-labelledby={titleId} className="w-45">
            {description}
          </InfotipContent>
        </Infotip>
      </div>
      <div>{children}</div>
    </div>
  )
}
export default memo(ItemPanel)
