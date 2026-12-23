import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import * as React from 'react'

const people = [
  { name: 'Evan Chen', email: 'evan@example.com', initials: 'EC' },
  { name: 'Sofia Rossi', email: 'sofia@example.com', initials: 'SR' },
  { name: 'Noah Kim', email: 'noah@example.com', initials: 'NK' },
]

export function SkeletonMatchContentDemo() {
  const [loading, setLoading] = React.useState(true)

  return (
    <div className="flex w-full max-w-72 flex-col gap-4">
      <Button
        size="sm"
        variant="secondary"
        className="self-center"
        onClick={() => setLoading((current) => !current)}
      >
        {loading ? 'Show content' : 'Show skeleton'}
      </Button>
      <ul aria-label="People" aria-busy={loading} className="flex flex-col gap-3">
        {people.map((person) => (
          <li key={person.email} className="flex items-center gap-3">
            {loading ? (
              <React.Fragment>
                <Skeleton className="size-8 rounded-full" />
                <div className="min-w-0 flex-1">
                  <SkeletonText className="w-24 system-sm-medium" />
                  <SkeletonText className="w-32 system-xs-regular" />
                </div>
              </React.Fragment>
            ) : (
              <React.Fragment>
                <Avatar aria-hidden="true">
                  <AvatarFallback>{person.initials}</AvatarFallback>
                </Avatar>
                <div className="min-w-0 flex-1">
                  <p className="truncate system-sm-medium text-text-primary">{person.name}</p>
                  <p className="truncate system-xs-regular text-text-tertiary">{person.email}</p>
                </div>
              </React.Fragment>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
