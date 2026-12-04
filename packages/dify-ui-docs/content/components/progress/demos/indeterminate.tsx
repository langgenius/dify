import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
} from '@langgenius/dify-ui/progress'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'

export function ProgressIndeterminateDemo() {
  return (
    <Progress value={null} className="flex w-full max-w-80 flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <ProgressLabel className="truncate">Preparing log export</ProgressLabel>
        <SpinnerIcon size="small" className="text-text-tertiary" />
      </div>
      <ProgressTrack>
        <ProgressIndicator />
      </ProgressTrack>
    </Progress>
  )
}
