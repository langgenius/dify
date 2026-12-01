import { buttonVariants } from '@langgenius/dify-ui/button'
import { PlanLimitUpgradeButton } from '@/app/components/billing/plan-limit/upgrade-button'
import Link from '@/next/link'

type AppPlanLockedDetailsProps = Readonly<{
  title: string
  description: string
  studioLinkLabel: string
  upgradeLabel: string
}>

export function AppPlanLockedDetails({
  title,
  description,
  studioLinkLabel,
  upgradeLabel,
}: AppPlanLockedDetailsProps) {
  return (
    <div className="flex flex-col items-center gap-4 text-center">
      <span
        aria-hidden
        className="flex size-14 items-center justify-center rounded-xl bg-background-default-dimmed shadow-xs shadow-shadow-shadow-4"
      >
        <span className="i-ri-lock-line size-6 text-text-tertiary" />
      </span>
      <h1 className="text-2xl/7 font-semibold text-text-primary">{title}</h1>
      <p className="max-w-115 text-sm/5.5 text-text-tertiary">{description}</p>
      <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
        <Link href="/apps" className={buttonVariants({ variant: 'secondary' })}>
          {studioLinkLabel}
        </Link>
        <PlanLimitUpgradeButton>{upgradeLabel}</PlanLimitUpgradeButton>
      </div>
    </div>
  )
}
