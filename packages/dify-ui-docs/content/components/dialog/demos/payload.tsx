import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'

type Member = {
  name: string
  email: string
  role: string
  lastActive: string
}

const members: Member[] = [
  { name: 'Ada Lovelace', email: 'ada@example.com', role: 'Owner', lastActive: 'Today' },
  { name: 'Alan Turing', email: 'alan@example.com', role: 'Editor', lastActive: 'Yesterday' },
  { name: 'Grace Hopper', email: 'grace@example.com', role: 'Member', lastActive: '3 days ago' },
]

export function DialogPayloadDemo() {
  const id = React.useId()

  return (
    <Dialog<Member>>
      {({ payload }) => (
        <React.Fragment>
          <ul className="w-full max-w-sm divide-y divide-divider-subtle">
            {members.map((member, index) => (
              <li key={member.email} className="flex items-center gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <p
                    id={`${id}-name-${index}`}
                    className="truncate system-sm-medium text-text-primary"
                  >
                    {member.name}
                  </p>
                  <p className="truncate system-xs-regular text-text-tertiary">{member.email}</p>
                </div>
                <DialogTrigger<Member>
                  payload={member}
                  aria-labelledby={`${id}-action-${index} ${id}-name-${index}`}
                  render={<Button size="small" />}
                >
                  <span id={`${id}-action-${index}`}>View</span>
                </DialogTrigger>
              </li>
            ))}
          </ul>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{payload?.name}</DialogTitle>
              <DialogDescription>{payload?.email}</DialogDescription>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
            <DialogBody>
              <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 system-sm-regular">
                <dt className="text-text-tertiary">Role</dt>
                <dd className="text-text-primary">{payload?.role}</dd>
                <dt className="text-text-tertiary">Last active</dt>
                <dd className="text-text-primary">{payload?.lastActive}</dd>
              </dl>
            </DialogBody>
            <DialogFooter>
              <DialogClose render={<Button />}>Close</DialogClose>
            </DialogFooter>
          </DialogContent>
        </React.Fragment>
      )}
    </Dialog>
  )
}
