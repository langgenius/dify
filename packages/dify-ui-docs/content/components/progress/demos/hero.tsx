import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
  ProgressValue,
} from '@langgenius/dify-ui/progress'

export function ProgressHeroDemo() {
  return (
    <Progress value={64} className="flex w-full max-w-80 flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <ProgressLabel className="truncate">Uploading product-handbook.pdf</ProgressLabel>
        <ProgressValue className="shrink-0" />
      </div>
      <ProgressTrack>
        <ProgressIndicator />
      </ProgressTrack>
    </Progress>
  )
}
