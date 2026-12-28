import { TextLink } from '@langgenius/dify-ui/text-link'

export function TextLinkHeroDemo() {
  return (
    <p className="max-w-md system-sm-regular text-text-secondary">
      Rotate workspace credentials in{' '}
      <TextLink
        href="https://example.com/settings/api-keys"
        onClick={(event) => event.preventDefault()}
      >
        API key settings
      </TextLink>
      .
    </p>
  )
}
