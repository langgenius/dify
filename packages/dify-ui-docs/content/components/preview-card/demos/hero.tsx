import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import {
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { TextLink } from '@langgenius/dify-ui/text-link'

export function PreviewCardHeroDemo() {
  return (
    <p className="max-w-md system-sm-regular text-text-secondary">
      The latest workflow revision was published by{' '}
      <PreviewCard>
        <PreviewCardTrigger
          href="https://example.com/members/ada-lovelace"
          onClick={(event) => event.preventDefault()}
          render={<TextLink />}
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
