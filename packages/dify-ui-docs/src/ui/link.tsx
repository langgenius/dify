import type { TextLinkProps as BaseTextLinkProps } from '@langgenius/dify-ui/text-link'
import { TextLink as BaseTextLink } from '@langgenius/dify-ui/text-link'
import { Link } from '@tanstack/react-router'
import { isExternalHref, resolveDocHref } from '../site/links'

type TextLinkProps = Omit<BaseTextLinkProps, 'render'>

function TextLink({ href = '', external, ...props }: TextLinkProps) {
  const location = resolveDocHref(href)

  return (
    <BaseTextLink
      {...props}
      href={location ? undefined : href}
      render={
        location ? (
          <Link to={location.to} params={location.params} hash={location.hash} />
        ) : undefined
      }
      external={external ?? isExternalHref(href)}
    />
  )
}

export { TextLink }
