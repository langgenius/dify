import type { TextLinkProps as BaseTextLinkProps } from '@langgenius/dify-ui/text-link'
import { TextLink as BaseTextLink } from '@langgenius/dify-ui/text-link'
import { useTranslation } from 'react-i18next'

export type TextLinkProps = BaseTextLinkProps

export function TextLink({ underline = 'hover', newTabLabel, ...props }: TextLinkProps) {
  const { t } = useTranslation(['common'])

  return (
    <BaseTextLink
      underline={underline}
      newTabLabel={newTabLabel ?? t(($) => $['operation.opensInNewTab'], { ns: 'common' })}
      {...props}
    />
  )
}
