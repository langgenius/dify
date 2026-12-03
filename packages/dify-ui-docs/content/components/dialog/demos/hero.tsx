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

export function DialogHeroDemo() {
  return (
    <Dialog>
      <DialogTrigger render={<Button />}>Start onboarding</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Welcome to Dify</DialogTitle>
          <DialogDescription>
            Setup takes about a minute and prepares your default models, datasets and API keys.
          </DialogDescription>
          <DialogHeaderCloseButton aria-label="Close dialog" />
        </DialogHeader>
        <DialogBody>
          <ol className="list-inside list-decimal space-y-1 system-sm-regular text-text-secondary">
            <li>Connect a model provider</li>
            <li>Import your first knowledge base</li>
            <li>Create an API key for your app</li>
          </ol>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button />}>Skip for now</DialogClose>
          <DialogClose render={<Button variant="primary" />}>Start setup</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
