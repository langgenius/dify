import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'

export function InfotipLinkDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col gap-2 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="system-sm-semibold text-text-primary">System prompt</span>
        <Infotip>
          <InfotipTrigger aria-label="Agent instructions" iconVariant="information" />
          <InfotipContent aria-label="Agent instructions" className="w-60">
            Describe the agent’s task and the rules it follows.{' '}
            <a
              href="https://docs.dify.ai"
              className="rounded-xs text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              target="_blank"
              rel="noreferrer"
            >
              Read the documentation
            </a>
          </InfotipContent>
        </Infotip>
      </div>
      <p className="rounded-lg bg-background-section px-3 py-2 system-xs-regular text-text-tertiary">
        Answer billing questions concisely and cite the help center.
      </p>
    </div>
  )
}
