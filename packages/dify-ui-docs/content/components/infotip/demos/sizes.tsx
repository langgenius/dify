import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

const rows = [
  {
    size: 'sm',
    topic: 'Top K',
    value: '3',
    explanation: 'The number of chunks returned for each query.',
    textClassName: 'system-xs-medium',
  },
  {
    size: 'md',
    topic: 'Score threshold',
    value: '0.50',
    explanation: 'Chunks scoring below this similarity are left out of the results.',
    textClassName: 'system-sm-medium',
  },
  {
    size: 'lg',
    topic: 'Rerank model',
    value: 'Cohere',
    explanation: 'Reorders the retrieved chunks by relevance before they reach the model.',
    textClassName: 'system-md-medium',
  },
] as const

function SizeRow({ size, topic, value, explanation, textClassName }: (typeof rows)[number]) {
  const labelId = React.useId()

  return (
    <div className="flex items-center justify-between gap-3 px-4 py-3">
      <div className={`flex min-w-0 items-center gap-1 text-text-secondary ${textClassName}`}>
        <span id={labelId} className="truncate">
          {topic}
        </span>
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} size={size} />
          <InfotipContent aria-labelledby={labelId} className="w-60">
            {explanation}
          </InfotipContent>
        </Infotip>
      </div>
      <span className="shrink-0 system-xs-regular text-text-tertiary tabular-nums">{value}</span>
    </div>
  )
}

export function InfotipSizesDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col divide-y divide-divider-subtle rounded-xl border border-divider-subtle bg-components-panel-bg">
      {rows.map((row) => (
        <SizeRow key={row.size} {...row} />
      ))}
    </div>
  )
}
