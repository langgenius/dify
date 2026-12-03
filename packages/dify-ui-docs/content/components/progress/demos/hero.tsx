import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
  ProgressValue,
} from '@langgenius/dify-ui/progress'

export function ProgressHeroDemo() {
  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <div className="flex items-center gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-background-section text-text-tertiary">
          <span aria-hidden="true" className="i-ri-file-pdf-2-line size-5" />
        </span>
        <div className="min-w-0 grow">
          <p className="truncate system-sm-semibold text-text-primary">product-handbook.pdf</p>
          <p className="truncate system-xs-regular text-text-tertiary tabular-nums">
            4.8 MB · Customer support knowledge base
          </p>
        </div>
      </div>
      <Progress value={64} className="mt-3.5 flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-4">
          <ProgressLabel className="truncate">Uploading document…</ProgressLabel>
          <ProgressValue />
        </div>
        <ProgressTrack>
          <ProgressIndicator />
        </ProgressTrack>
      </Progress>
    </div>
  )
}
