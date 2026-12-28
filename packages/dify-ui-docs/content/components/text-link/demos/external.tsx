import { TextLink } from '@langgenius/dify-ui/text-link'

export function TextLinkExternalDemo() {
  return (
    <p className="max-w-md system-sm-regular text-text-secondary">
      Follow the{' '}
      <TextLink href="https://docs.dify.ai" target="_blank">
        deployment guide
      </TextLink>{' '}
      to configure HTTPS for your workspace.
    </p>
  )
}
