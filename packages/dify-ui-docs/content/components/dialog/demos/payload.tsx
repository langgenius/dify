import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'

type Member = {
  name: string
  email: string
}

const members: Member[] = [
  { name: 'Ada Lovelace', email: 'ada@example.com' },
  { name: 'Alan Turing', email: 'alan@example.com' },
]

export function DialogPayloadDemo() {
  return (
    <Dialog<Member>>
      {({ payload }) => (
        <>
          <ul className="flex flex-col gap-2">
            {members.map((member) => (
              <li
                key={member.email}
                className="flex items-center gap-3 system-sm-regular text-text-secondary"
              >
                <span className="w-32">{member.name}</span>
                <DialogTrigger<Member> payload={member} render={<Button size="small" />}>
                  View profile
                </DialogTrigger>
              </li>
            ))}
          </ul>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{payload?.name}</DialogTitle>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
            <DialogBody>
              <p className="pb-3 system-sm-regular text-text-secondary">{payload?.email}</p>
            </DialogBody>
          </DialogContent>
        </>
      )}
    </Dialog>
  )
}
