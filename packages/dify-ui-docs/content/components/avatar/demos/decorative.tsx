import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'

const members = [
  {
    name: 'Evan Chen',
    email: 'evan@example.com',
    initials: 'EC',
    role: 'Owner',
    color: 'bg-components-icon-bg-blue-solid',
  },
  {
    name: 'Sofia Rossi',
    email: 'sofia@example.com',
    initials: 'SR',
    role: 'Editor',
    color: 'bg-components-icon-bg-orange-dark-solid',
  },
]

export function AvatarDecorativeDemo() {
  return (
    <ul className="flex w-full max-w-80 flex-col gap-3">
      {members.map((member) => (
        <li key={member.email} className="flex items-center gap-3">
          <Avatar size="lg" aria-hidden="true">
            <AvatarFallback className={member.color}>{member.initials}</AvatarFallback>
          </Avatar>
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="truncate system-sm-medium text-text-primary">{member.name}</span>
            <span className="truncate system-xs-regular text-text-tertiary">{member.email}</span>
          </div>
          <span className="shrink-0 system-xs-regular text-text-tertiary">{member.role}</span>
        </li>
      ))}
    </ul>
  )
}
