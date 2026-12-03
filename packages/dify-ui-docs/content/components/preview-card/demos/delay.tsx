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
    <div className="w-full max-w-64 overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-3.5 py-2.5">
        <span className="system-xs-semibold text-text-secondary">Workspace members</span>
        <span className="system-xs-regular text-text-tertiary tabular-nums">{members.length}</span>
      </div>
      <ul className="flex flex-col divide-y divide-divider-subtle">
        {members.map((member) => (
          <li key={member.id} className="flex items-center gap-2.5 px-3.5 py-2.5">
            <Avatar size="sm" aria-hidden="true">
              <AvatarFallback>{member.initials}</AvatarFallback>
            </Avatar>
            <PreviewCard>
              <PreviewCardTrigger
                delay={200}
                closeDelay={100}
                href={`#members/${member.id}`}
                className="truncate rounded-xs system-sm-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              >
                {member.name}
              </PreviewCardTrigger>
              <PreviewCardContent side="right" className="flex w-64 items-center gap-3 p-3">
                <Avatar size="lg" aria-hidden="true">
                  <AvatarFallback>{member.initials}</AvatarFallback>
                </Avatar>
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="system-sm-semibold text-text-primary">{member.name}</span>
                  <span className="truncate system-xs-regular text-text-tertiary">
                    {member.email}
                  </span>
                  <span className="system-xs-regular text-text-secondary">{member.role}</span>
                </div>
              </PreviewCardContent>
            </PreviewCard>
          </li>
        ))}
      </ul>
    </div>
  )
}
