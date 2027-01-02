import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { TextLink } from '@langgenius/dify-ui/text-link'
import * as React from 'react'

type Member = {
  id: string
  name: string
  initials: string
  role: string
  email: string
}

const members: Member[] = [
  { id: 'ada', name: 'Ada Lovelace', initials: 'AL', role: 'Admin', email: 'ada@example.com' },
  { id: 'alan', name: 'Alan Turing', initials: 'AT', role: 'Editor', email: 'alan@example.com' },
  { id: 'grace', name: 'Grace Hopper', initials: 'GH', role: 'Editor', email: 'grace@example.com' },
  {
    id: 'margaret',
    name: 'Margaret Hamilton',
    initials: 'MH',
    role: 'Member',
    email: 'margaret@example.com',
  },
]

export function PreviewCardDelayDemo() {
  const [handle] = React.useState(() => createPreviewCardHandle<Member>())

  return (
    <React.Fragment>
      <ul className="flex w-full max-w-64 flex-col divide-y divide-divider-subtle">
        {members.map((member) => (
          <li key={member.id} className="flex items-center gap-2.5 py-2.5">
            <Avatar size="sm" aria-hidden="true">
              <AvatarFallback>{member.initials}</AvatarFallback>
            </Avatar>
            <PreviewCardTrigger
              handle={handle}
              payload={member}
              delay={200}
              closeDelay={100}
              href={`https://example.com/members/${member.id}`}
              onClick={(event) => event.preventDefault()}
              render={<TextLink />}
              className="min-w-0 truncate py-0.5 system-sm-medium"
            >
              {member.name}
            </PreviewCardTrigger>
          </li>
        ))}
      </ul>
      <PreviewCard handle={handle}>
        {({ payload }) => (
          <PreviewCardContent
            side="inline-end"
            className="flex w-64 max-w-[calc(100vw-2rem)] items-center gap-3 p-3"
          >
            <Avatar size="lg" aria-hidden="true">
              <AvatarFallback>{payload?.initials}</AvatarFallback>
            </Avatar>
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="truncate system-sm-semibold text-text-primary">{payload?.name}</span>
              <span className="truncate system-xs-regular text-text-tertiary">
                {payload?.email}
              </span>
              <span className="system-xs-regular text-text-secondary">{payload?.role}</span>
            </div>
          </PreviewCardContent>
        )}
      </PreviewCard>
    </React.Fragment>
  )
}
