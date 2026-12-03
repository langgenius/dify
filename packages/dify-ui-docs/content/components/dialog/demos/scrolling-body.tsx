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

const notes = [
  { title: 'Parallel branches', body: 'Run independent workflow branches at the same time.' },
  { title: 'Model fallback', body: 'Retry a failed LLM node with a backup model.' },
  { title: 'Knowledge metadata', body: 'Filter retrieval by document metadata fields.' },
  { title: 'Variable inspector', body: 'Inspect every node variable after a debug run.' },
  { title: 'Faster indexing', body: 'Large PDF files index up to twice as fast.' },
  { title: 'Structured output', body: 'Validate LLM output against a JSON schema.' },
  { title: 'Conversation export', body: 'Export chat logs as CSV from the Logs page.' },
  { title: 'Plugin sandbox', body: 'Plugins run with per-workspace resource limits.' },
  { title: 'Annotation reply', body: 'Answer matching questions from saved annotations.' },
  { title: 'Webhook trigger', body: 'Start a workflow from an incoming HTTP request.' },
  { title: 'Iteration errors', body: 'Choose whether a failed item stops the iteration.' },
  { title: 'Dark theme', body: 'The console follows the system color scheme.' },
]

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
          <ul className="flex flex-col gap-2">
            {notes.map((note) => (
              <li
                key={note.title}
                className="rounded-lg bg-background-section px-3 py-2.5 system-sm-regular text-text-secondary"
              >
                <h3 className="system-sm-semibold text-text-primary">{note.title}</h3>
                <p className="mt-0.5">{note.body}</p>
              </li>
            ))}
          </ul>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="primary" />}>Done</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
