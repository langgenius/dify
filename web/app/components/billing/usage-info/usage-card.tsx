import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useId } from 'react'

type Props = {
  className?: string
  iconClassName?: string
  name: string
  help?: ReactNode
  value: ReactNode
  aside?: ReactNode
  footer?: ReactNode
}

const UsageCard = ({ className, iconClassName, name, help, value, aside, footer }: Props) => {
  const labelId = useId()

  return (
    <div
      role="group"
      aria-labelledby={labelId}
      className={cn('flex flex-col gap-2 rounded-xl bg-components-panel-bg p-4', className)}
    >
      {iconClassName ? (
        <span aria-hidden className={cn(iconClassName, 'size-4 text-text-tertiary')} />
      ) : null}
      <dl className="flex flex-col gap-2">
        <dt className="flex items-center gap-1 system-xs-medium text-text-tertiary">
          <span id={labelId}>{name}</span>
          {help ? (
            <Infotip>
              <InfotipTrigger aria-labelledby={labelId} />
              <InfotipContent aria-labelledby={labelId} className="w-45">
                {help}
              </InfotipContent>
            </Infotip>
          ) : null}
        </dt>
        <dd
          data-testid="billing-quota-value"
          className="flex items-center gap-1 system-md-semibold text-text-primary"
        >
          {value}
          {aside}
        </dd>
      </dl>
      {footer}
    </div>
  )
}

export default UsageCard
