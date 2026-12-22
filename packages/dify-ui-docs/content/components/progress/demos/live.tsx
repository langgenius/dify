import { Button } from '@langgenius/dify-ui/button'
import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
  ProgressValue,
} from '@langgenius/dify-ui/progress'
import * as React from 'react'

const total = 24

export function ProgressLiveDemo() {
  const [indexed, setIndexed] = React.useState<number | null>(null)

  React.useEffect(() => {
    if (indexed === null || indexed >= total) return
    const timer = setTimeout(() => setIndexed(indexed + 1), 150)
    return () => clearTimeout(timer)
  }, [indexed])

  const running = indexed !== null && indexed < total
  const labelId = React.useId()

  return (
    <div className="flex w-full max-w-80 flex-col gap-4">
      <Progress
        value={indexed ?? 0}
        max={total}
        getAriaValueText={(_formattedValue, value) => `${value ?? 0} of ${total} segments`}
        className="flex flex-col gap-2"
      >
        <div className="flex items-center justify-between gap-2">
          <ProgressLabel className="truncate">Indexing segments</ProgressLabel>
          <ProgressValue className="shrink-0">
            {(_formattedValue, value) => `${value ?? 0} / ${total}`}
          </ProgressValue>
        </div>
        <ProgressTrack>
          <ProgressIndicator />
        </ProgressTrack>
      </Progress>
      <Button
        className="self-start"
        loading={running}
        aria-labelledby={labelId}
        onClick={() => setIndexed(0)}
      >
        <span id={labelId}>
          {running ? 'Indexing…' : indexed === total ? 'Re-index' : 'Start indexing'}
        </span>
      </Button>
    </div>
  )
}
