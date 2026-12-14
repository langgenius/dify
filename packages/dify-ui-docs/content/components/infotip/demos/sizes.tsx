import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

const rows = [
  {
    size: 'sm',
    topic: 'Top K',
    explanation: 'The number of chunks returned for each query.',
    textClassName: 'system-xs-medium',
  },
  {
    size: 'md',
    topic: 'Score threshold',
    explanation: 'Chunks scoring below this similarity are left out of the results.',
    textClassName: 'system-sm-medium',
  },
  {
    size: 'lg',
    topic: 'Rerank model',
    explanation: 'Reorders the retrieved chunks by relevance before they reach the model.',
    textClassName: 'system-md-medium',
  },
] as const

function SizeRow({ size, topic, explanation, textClassName }: (typeof rows)[number]) {
  const labelId = React.useId()

  return (
    <li className="flex items-center justify-between gap-3 py-2.5">
      <div className={`flex min-w-0 items-center gap-1 text-text-secondary ${textClassName}`}>
        <span id={labelId} className="truncate">
          {topic}
        </span>
        <Infotip>
          <InfotipTrigger
            aria-labelledby={labelId}
            size={size}
            className="data-popup-open:text-text-secondary"
          />
          <InfotipContent aria-labelledby={labelId} className="w-60">
            {explanation}
          </InfotipContent>
        </Infotip>
      </div>
      <span className="shrink-0 font-mono system-xs-regular text-text-tertiary">{size}</span>
    </li>
  )
}

export function InfotipSizesDemo() {
  return (
    <ul className="flex w-full max-w-72 flex-col divide-y divide-divider-subtle">
      {rows.map((row) => (
        <SizeRow key={row.size} {...row} />
      ))}
    </ul>
  )
}
