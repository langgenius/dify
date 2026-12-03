import { Button } from '@langgenius/dify-ui/button'

export function ButtonVariantsDemo() {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary">Primary</Button>
        <Button variant="secondary">Secondary</Button>
        <Button variant="tertiary">Tertiary</Button>
        <Button variant="ghost">Ghost</Button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary-accent">Secondary accent</Button>
        <Button variant="ghost-accent">Ghost accent</Button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" tone="destructive">
          Delete
        </Button>
        <Button variant="secondary" tone="destructive">
          Remove member
        </Button>
        <Button variant="tertiary" tone="destructive">
          Revoke
        </Button>
        <Button variant="ghost" tone="destructive">
          Discard
        </Button>
      </div>
    </div>
  )
}
