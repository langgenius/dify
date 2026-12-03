import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'

export function InfotipLinkDemo() {
  return (
    <Infotip>
      <InfotipTrigger aria-label="Agent instructions" iconVariant="information" />
      <InfotipContent aria-label="Agent instructions" className="w-60">
        Describe the agent’s task and the rules it follows.{' '}
        <a
          href="https://docs.dify.ai"
          className="text-text-accent hover:underline"
          target="_blank"
          rel="noreferrer"
        >
          Read the documentation
        </a>
      </InfotipContent>
    </Infotip>
  )
}
