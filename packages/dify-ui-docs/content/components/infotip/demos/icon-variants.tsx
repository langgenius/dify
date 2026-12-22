import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

const variants = [
  {
    iconVariant: 'question',
    topic: 'Top K',
    explanation: 'The number of chunks returned for each query.',
  },
  {
    iconVariant: 'information',
    topic: 'Model context',
    explanation: 'Includes retrieved chunks, system instructions and recent conversation turns.',
  },
  {
    iconVariant: 'warning',
    topic: 'Legacy indexing',
    explanation: 'Keyword-only indexing skips semantic search and reduces recall on long queries.',
  },
] as const

function VariantRow({ iconVariant, topic, explanation }: (typeof variants)[number]) {
  const labelId = React.useId()

  return (
    <li className="flex items-center justify-between gap-3 py-2.5">
      <div className="flex min-w-0 items-center gap-1 system-sm-medium text-text-secondary">
        <span id={labelId} className="truncate">
          {topic}
        </span>
        <Infotip>
          <InfotipTrigger
            aria-labelledby={labelId}
            iconVariant={iconVariant}
            className="data-popup-open:text-text-secondary"
          />
          <InfotipContent aria-labelledby={labelId} className="w-60">
            {explanation}
          </InfotipContent>
        </Infotip>
      </div>
      <span className="shrink-0 font-mono system-xs-regular text-text-tertiary">{iconVariant}</span>
    </li>
  )
}

export function InfotipIconVariantsDemo() {
  return (
    <ul className="flex w-full max-w-72 flex-col divide-y divide-divider-subtle">
      {variants.map((variant) => (
        <VariantRow key={variant.iconVariant} {...variant} />
      ))}
    </ul>
  )
}
