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

const notes = [
  {
    title: 'Parallel branches',
    body: 'Run independent workflow branches at the same time and merge their outputs downstream.',
  },
  {
    title: 'Model fallback',
    body: 'Retry a failed LLM node automatically with a backup provider or smaller model.',
  },
  {
    title: 'Knowledge metadata',
    body: 'Attach custom metadata fields to documents and filter retrieval results per request.',
  },
  {
    title: 'Variable inspector',
    body: 'Inspect and edit node variables directly after a debug run without restarting the graph.',
  },
  {
    title: 'Faster PDF indexing',
    body: 'Large multi-column PDFs parse tables and headings up to twice as fast during ingestion.',
  },
  {
    title: 'Structured output',
    body: 'Validate LLM responses against a JSON schema and expose typed fields to later nodes.',
  },
  {
    title: 'Conversation export',
    body: 'Export filtered chat logs and feedback annotations as CSV from the Logs page.',
  },
  {
    title: 'Plugin sandbox',
    body: 'Custom tools and model plugins run with per-workspace CPU, memory and network limits.',
  },
  {
    title: 'Annotation reply',
    body: 'Match incoming user questions against curated answers before invoking the language model.',
  },
  {
    title: 'Webhook trigger',
    body: 'Start a workflow from an incoming HTTP request with signature verification.',
  },
  {
    title: 'Iteration error handling',
    body: 'Choose whether a failed item stops the iteration, skips the entry or continues with null.',
  },
  {
    title: 'Prompt version history',
    body: 'Compare published prompt revisions side by side and restore any previous snapshot.',
  },
  {
    title: 'Draft autosave',
    body: 'Workflow edits save continuously in the background and warn before overwriting changes.',
  },
  {
    title: 'Hybrid retrieval weights',
    body: 'Tune semantic and keyword score weights independently for each knowledge base.',
  },
  {
    title: 'Streaming code node',
    body: 'Stream incremental chunks from Python and JavaScript nodes into the final answer.',
  },
  {
    title: 'Scoped API keys',
    body: 'Issue separate service keys per environment and revoke compromised keys immediately.',
  },
  {
    title: 'Rate-limit headers',
    body: 'API responses now include remaining quota and reset timestamps for client backoff.',
  },
  {
    title: 'Evaluation datasets',
    body: 'Run regression suites across saved test cases before promoting a workflow to production.',
  },
  {
    title: 'Audit trail export',
    body: 'Workspace owners can export member role changes and key events for compliance review.',
  },
  {
    title: 'Theme support',
    body: 'Switch between light and dark themes or follow your operating system preference.',
  },
]

export function DialogScrollingBodyDemo() {
  return (
    <Dialog>
      <DialogTrigger render={<Button />}>Read release notes</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Release notes</DialogTitle>
          <DialogDescription>
            Highlights across workflows, knowledge bases and plugins.
          </DialogDescription>
          <DialogHeaderCloseButton aria-label="Close dialog" />
        </DialogHeader>
        <DialogBody>
          <ul className="divide-y divide-divider-subtle">
            {notes.map((note) => (
              <li key={note.title} className="py-3 first:pt-0 last:pb-0">
                <h3 className="system-sm-semibold text-text-primary">{note.title}</h3>
                <p className="mt-1 system-sm-regular text-text-secondary">{note.body}</p>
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
