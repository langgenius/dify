import { Button } from '@langgenius/dify-ui/button'

type AppRetentionNoticeProps = Readonly<{
  title: string
  description: string
  actionLabel: string
  onChooseApps: () => void
}>

export function AppRetentionNotice({
  title,
  description,
  actionLabel,
  onChooseApps,
}: AppRetentionNoticeProps) {
  return (
    <div className="py-2">
      <div className="relative isolate flex items-start gap-0.5 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-2 shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 -z-1 bg-linear-130 from-components-badge-status-light-normal-halo from-13% to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-230"
        />
        <span
          aria-hidden
          className="mx-1 mt-1.5 i-ri-information-fill size-4 shrink-0 text-text-accent"
        />
        <div className="flex min-w-0 flex-1 flex-wrap items-start justify-between gap-x-2 gap-y-1 py-1">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="system-md-semibold text-text-primary">{title}</p>
            <p className="system-xs-regular text-text-secondary">{description}</p>
          </div>
          <Button
            variant="secondary"
            size="medium"
            className="mt-1 shrink-0"
            onClick={onChooseApps}
          >
            {actionLabel}
          </Button>
        </div>
      </div>
    </div>
  )
}
