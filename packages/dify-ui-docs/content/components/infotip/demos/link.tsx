import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { TextLink } from '@langgenius/dify-ui/text-link'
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
          <TextLink href="https://docs.dify.ai" target="_blank">
            Read the documentation
          </TextLink>
        </InfotipContent>
      </Infotip>
    </div>
  )
}
