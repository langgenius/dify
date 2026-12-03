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
    <div className={`flex items-center gap-1 text-text-secondary ${textClassName}`}>
      <span id={labelId}>{topic}</span>
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} size={size} />
        <InfotipContent aria-labelledby={labelId}>{explanation}</InfotipContent>
      </Infotip>
    </div>
  )
}

export function InfotipSizesDemo() {
  return (
    <div className="flex flex-col gap-3">
      {rows.map((row) => (
        <SizeRow key={row.size} {...row} />
      ))}
    </div>
  )
}
