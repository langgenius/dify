import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

export function InfotipLinkDemo() {
  const labelId = React.useId()

  return (
    <div className="flex items-center gap-1">
      <span id={labelId} className="system-sm-medium text-text-secondary">
        System prompt
      </span>
      <Infotip>
        <InfotipTrigger
          aria-labelledby={labelId}
          iconVariant="information"
          className="data-popup-open:text-text-secondary"
        />
        <InfotipContent aria-labelledby={labelId} className="w-60">
          Describe the agent’s task and the rules it follows.{' '}
          <a
            href="https://docs.dify.ai"
            className="rounded-xs font-medium text-text-accent underline decoration-text-accent/70 decoration-1 underline-offset-[0.2em] outline-offset-2 outline-state-accent-solid transition-colors hover:decoration-current hover:decoration-2 focus-visible:outline-2 focus-visible:outline-solid active:opacity-80"
            target="_blank"
            rel="noreferrer"
          >
            Read the documentation
          </a>
        </InfotipContent>
      </Infotip>
    </div>
  )
}
