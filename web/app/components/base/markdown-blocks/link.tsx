/**
 * @fileoverview Link component for rendering <a> tags in Markdown.
 * Extracted from the main markdown renderer for modularity.
 * Handles special rendering for "abbr:" type links for interactive chat actions.
 */
import type { MouseEvent } from 'react'
import { useChatConfigContext } from '@/app/components/base/chat/chat/context'
import { isValidUrl } from './utils'

const filePreviewPathPattern = /\/files\/[^/?#]+\/file-preview(?:[?#]|$)/
const asAttachmentParamPattern = /[?&]as_attachment=/

const withFilePreviewAttachment = (href: string) => {
  if (!filePreviewPathPattern.test(href) || asAttachmentParamPattern.test(href)) return href

  // The href comes from the rendered message payload, so it can be malformed (an out-of-range
  // port, an unclosed IPv6 host). Failing to upgrade it to attachment mode must not crash the
  // whole conversation render, so keep the original href when the URL cannot be parsed.
  try {
    const url = new URL(href, 'http://dify.local')
    url.searchParams.set('as_attachment', 'true')

    return href.startsWith('//') ? url.href.replace(url.protocol, '') : url.href
  } catch {
    return href
  }
}

const Link = ({ node, children, ...props }: any) => {
  const { onSend } = useChatConfigContext()
  const commonClassName = 'underline decoration-primary-700! decoration-dashed'
  if (node.properties?.href && node.properties.href?.toString().startsWith('abbr')) {
    const hidden_text = decodeURIComponent(node.properties.href.toString().split('abbr:')[1])

    return (
      <button
        type="button"
        className={`${commonClassName} inline appearance-none border-0 bg-transparent p-0 text-inherit`}
        onClick={() => {
          void onSend?.(hidden_text)
        }}
        title={node.children[0]?.value || ''}
      >
        {node.children[0]?.value || ''}
      </button>
    )
  } else {
    const rawHref = props.href || node.properties?.href
    const href = rawHref?.toString()
    if (href && /^#[\w-]+$/.test(href)) {
      const handleClick = (e: MouseEvent<HTMLAnchorElement>) => {
        e.preventDefault()
        // scroll to target element if exists within the answer container
        const answerContainer = e.currentTarget.closest('.chat-answer-container')

        if (answerContainer) {
          const targetId = CSS.escape(href.toString().substring(1))
          const targetElement = answerContainer.querySelector(`[id="${targetId}"]`)
          if (targetElement) targetElement.scrollIntoView({ behavior: 'smooth' })
        }
      }
      return (
        <a href={href} onClick={handleClick} className={commonClassName}>
          {children || 'ScrollView'}
        </a>
      )
    }

    if (!href || !isValidUrl(href)) return <span>{children}</span>

    return (
      <a
        href={withFilePreviewAttachment(href)}
        target="_blank"
        rel="noopener noreferrer"
        className={commonClassName}
      >
        {children || 'Download'}
      </a>
    )
  }
}

export default Link
