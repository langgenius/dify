import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import {
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'

export function PreviewCardHeroDemo() {
  return (
    <div className="flex w-full max-w-md flex-col gap-1.5 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3.5">
      <div className="flex items-center justify-between gap-2">
        <span className="system-xs-semibold text-text-primary">Latest publish</span>
        <span className="system-xs-regular text-text-tertiary tabular-nums">v2.4</span>
      </div>
      <p className="system-sm-regular text-text-secondary">
        The last change to this workflow was published by{' '}
        <PreviewCard>
          <PreviewCardTrigger
            href="#members/ada-lovelace"
            className="rounded-xs font-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            Ada Lovelace
          </PreviewCardTrigger>
          <PreviewCardContent className="flex w-72 items-start gap-3 p-3">
            <Avatar size="lg" aria-hidden="true">
              <AvatarFallback>AL</AvatarFallback>
            </Avatar>
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="system-sm-semibold text-text-primary">Ada Lovelace</span>
              <span className="truncate system-xs-regular text-text-tertiary">ada@example.com</span>
              <span className="pt-1 system-xs-regular text-text-secondary">
                Admin · Joined March 2025
              </span>
            </div>
          </PreviewCardContent>
        </PreviewCard>{' '}
        two hours ago.
      </p>
    </div>
  )
}
