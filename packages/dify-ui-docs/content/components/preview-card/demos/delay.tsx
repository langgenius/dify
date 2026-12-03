import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import {
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'

const members = [
  { id: 'ada', name: 'Ada Lovelace', initials: 'AL', role: 'Admin', email: 'ada@example.com' },
  { id: 'alan', name: 'Alan Turing', initials: 'AT', role: 'Editor', email: 'alan@example.com' },
  { id: 'grace', name: 'Grace Hopper', initials: 'GH', role: 'Editor', email: 'grace@example.com' },
]

export function PreviewCardDelayDemo() {
  return (
    <ul className="flex w-64 flex-col">
      {members.map((member) => (
        <li key={member.id} className="flex items-center justify-between py-1.5">
          <PreviewCard>
            <PreviewCardTrigger
              delay={200}
              closeDelay={100}
              href={`#members/${member.id}`}
              className="system-sm-medium text-text-accent hover:underline"
            >
              {member.name}
            </PreviewCardTrigger>
            <PreviewCardContent side="right" className="flex w-60 items-center gap-3 p-3">
              <Avatar size="lg" aria-hidden="true">
                <AvatarFallback>{member.initials}</AvatarFallback>
              </Avatar>
              <div className="flex min-w-0 flex-col">
                <span className="system-sm-semibold text-text-primary">{member.name}</span>
                <span className="truncate system-xs-regular text-text-tertiary">
                  {member.email}
                </span>
              </div>
            </PreviewCardContent>
          </PreviewCard>
          <span className="system-xs-regular text-text-tertiary">{member.role}</span>
        </li>
      ))}
    </ul>
  )
}
