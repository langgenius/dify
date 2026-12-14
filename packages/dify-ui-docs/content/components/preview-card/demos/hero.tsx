import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import {
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'

const linkClassName =
  'rounded-xs font-medium text-text-accent underline decoration-text-accent/70 decoration-1 underline-offset-[0.2em] outline-offset-2 outline-state-accent-solid transition-colors hover:decoration-current hover:decoration-2 active:opacity-80 focus-visible:outline-2 focus-visible:outline-solid data-popup-open:decoration-current data-popup-open:decoration-2'

export function PreviewCardHeroDemo() {
  return (
    <p className="max-w-md system-sm-regular text-text-secondary">
      The latest workflow revision was published by{' '}
      <PreviewCard>
        <PreviewCardTrigger
          href="https://example.com/members/ada-lovelace"
          onClick={(event) => event.preventDefault()}
          className={linkClassName}
        >
          Ada Lovelace
        </PreviewCardTrigger>
        <PreviewCardContent className="flex w-72 max-w-[calc(100vw-2rem)] items-start gap-3 p-3">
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
  )
}
