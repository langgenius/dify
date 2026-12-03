import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'

const notes = Array.from({ length: 24 }, (_, index) => ({
  id: index + 1,
  body: 'Refined a workflow behavior so long content overflows and scrolls inside the dialog.',
}))

export function DialogScrollingBodyDemo() {
  return (
    <Dialog>
      <DialogTrigger render={<Button />}>Read release notes</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Release notes</DialogTitle>
          <DialogHeaderCloseButton aria-label="Close dialog" />
        </DialogHeader>
        <DialogBody>
          <ol className="flex flex-col gap-3">
            {notes.map((note) => (
              <li
                key={note.id}
                className="rounded-lg bg-background-default-subtle px-3 py-2 system-sm-regular text-text-secondary"
              >
                <h3 className="system-sm-medium text-text-primary">Improvement #{note.id}</h3>
                <p>{note.body}</p>
              </li>
            ))}
          </ol>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="primary" />}>Done</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
