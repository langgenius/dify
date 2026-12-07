'use client'
import type { FC, JSX } from 'react'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useId } from 'react'

export const Item: FC<{ title: string; tooltip: string; children: JSX.Element }> = ({
  title,
  tooltip,
  children,
}) => {
  const titleId = useId()

  return (
    <div>
      <div className="mb-1 flex items-center space-x-1">
        <div id={titleId} className="py-1 system-sm-semibold text-text-secondary">
          {title}
        </div>
        <Infotip>
          <InfotipTrigger aria-labelledby={titleId} />
          <InfotipContent aria-labelledby={titleId} className="max-w-50">
            {tooltip}
          </InfotipContent>
        </Infotip>
      </div>
      <div>{children}</div>
    </div>
  )
}
