import type { ReactNode } from 'react'
import UsageCard from './usage-card'

type Props = {
  iconClassName: string
  name: string
  tooltip?: string
  value: ReactNode
  unit?: string
}

const PlanLimitInfo = ({ iconClassName, name, tooltip, value, unit }: Props) => (
  <UsageCard
    iconClassName={iconClassName}
    name={name}
    help={tooltip ? <p>{tooltip}</p> : undefined}
    value={value}
    aside={
      unit ? (
        <span className="ms-auto system-xs-regular text-text-tertiary">{unit}</span>
      ) : undefined
    }
  />
)

export default PlanLimitInfo
