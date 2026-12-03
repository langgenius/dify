import { IconButton } from '@langgenius/dify-ui/icon-button'

export function IconButtonVariantsDemo() {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <IconButton aria-label="Edit app" size="lg">
          <span aria-hidden="true" className="i-ri-edit-line size-4" />
        </IconButton>
        <IconButton aria-label="Create app" size="lg" variant="primary">
          <span aria-hidden="true" className="i-ri-add-line size-4" />
        </IconButton>
        <IconButton aria-label="Refresh" size="lg" variant="secondary">
          <span aria-hidden="true" className="i-ri-refresh-line size-4" />
        </IconButton>
        <IconButton aria-label="Share" size="lg" variant="secondary-accent">
          <span aria-hidden="true" className="i-ri-share-line size-4" />
        </IconButton>
        <IconButton aria-label="Filter" size="lg" variant="tertiary">
          <span aria-hidden="true" className="i-ri-filter-3-line size-4" />
        </IconButton>
        <IconButton aria-label="Expand" size="lg" variant="ghost">
          <span aria-hidden="true" className="i-ri-expand-diagonal-line size-4" />
        </IconButton>
        <IconButton aria-label="Generate with AI" size="lg" variant="ghost-accent">
          <span aria-hidden="true" className="i-ri-sparkling-line size-4" />
        </IconButton>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <IconButton aria-label="Remove variable" size="lg" tone="destructive">
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
        </IconButton>
        <IconButton aria-label="Delete app" size="lg" variant="primary" tone="destructive">
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
        </IconButton>
        <IconButton
          aria-label="Delete knowledge base"
          size="lg"
          variant="secondary"
          tone="destructive"
        >
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
        </IconButton>
        <IconButton aria-label="Revoke API key" size="lg" variant="ghost" tone="destructive">
          <span aria-hidden="true" className="i-ri-forbid-line size-4" />
        </IconButton>
        <IconButton aria-label="Delete document" size="lg" disabled>
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
        </IconButton>
      </div>
    </div>
  )
}
