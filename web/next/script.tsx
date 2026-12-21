import type { ReactNode, ScriptHTMLAttributes } from 'react'
import { useEffect, useRef } from 'react'

export type ScriptProps = Omit<ScriptHTMLAttributes<HTMLScriptElement>, 'onLoad' | 'onError'> & {
  strategy?: 'beforeInteractive' | 'afterInteractive' | 'lazyOnload' | 'worker'
  onLoad?: () => void
  onReady?: () => void
  onError?: (error: unknown) => void
}

function resolveInlineScriptCode(
  dangerouslySetInnerHTML: ScriptProps['dangerouslySetInnerHTML'],
  children: ReactNode,
): string | undefined {
  if (typeof dangerouslySetInnerHTML?.__html === 'string') {
    return dangerouslySetInnerHTML.__html
  }
  if (typeof children === 'string') {
    return children
  }
  if (Array.isArray(children) && children.every((item) => typeof item === 'string')) {
    return children.join('')
  }
  return undefined
}

export default function Script({
  id,
  src,
  nonce,
  type,
  crossOrigin,
  integrity,
  referrerPolicy,
  async: asyncProp = true,
  defer,
  strategy: _strategy,
  onLoad,
  onReady,
  onError,
  dangerouslySetInnerHTML,
  children,
  ...rest
}: ScriptProps) {
  const inlineCode = resolveInlineScriptCode(dangerouslySetInnerHTML, children)
  const executedInlineRef = useRef<string | null>(null)

  useEffect(() => {
    if (!src) {
      if (!inlineCode) {
        onLoad?.()
        onReady?.()
        return
      }

      if (id) {
        const existing = document.querySelector<HTMLScriptElement>(`script#${CSS.escape(id)}`)
        if (existing) {
          onLoad?.()
          onReady?.()
          return
        }
      } else if (executedInlineRef.current === inlineCode) {
        onLoad?.()
        onReady?.()
        return
      }

      const script = document.createElement('script')
      if (id) script.id = id
      if (type) script.type = type
      if (nonce) script.nonce = nonce
      for (const [key, value] of Object.entries(rest)) {
        if (key.startsWith('data-') && value !== undefined && value !== null) {
          script.setAttribute(key, String(value))
        }
      }
      script.dataset.loaded = 'true'
      script.text = inlineCode
      executedInlineRef.current = inlineCode
      document.head.appendChild(script)
      onLoad?.()
      onReady?.()
      return
    }

    const selector = id ? `script#${CSS.escape(id)}` : `script[src="${CSS.escape(src)}"]`
    const existing = document.querySelector<HTMLScriptElement>(selector)
    if (existing) {
      if (existing.dataset.loaded === 'true') {
        onLoad?.()
        onReady?.()
        return
      }
      const handleExistingLoad = () => {
        onLoad?.()
        onReady?.()
      }
      const handleExistingError = (event: ErrorEvent) => {
        onError?.(event)
      }
      existing.addEventListener('load', handleExistingLoad, { once: true })
      existing.addEventListener('error', handleExistingError, { once: true })
      return () => {
        existing.removeEventListener('load', handleExistingLoad)
        existing.removeEventListener('error', handleExistingError)
      }
    }

    const script = document.createElement('script')
    if (id) script.id = id
    script.src = src
    if (type) script.type = type
    if (nonce) script.nonce = nonce
    if (crossOrigin) script.crossOrigin = crossOrigin
    if (integrity) script.integrity = integrity
    if (referrerPolicy) script.referrerPolicy = referrerPolicy
    script.async = asyncProp
    if (defer !== undefined) script.defer = defer

    for (const [key, value] of Object.entries(rest)) {
      if (key.startsWith('data-') && value !== undefined && value !== null)
        script.setAttribute(key, String(value))
    }

    const handleLoad = () => {
      script.dataset.loaded = 'true'
      onLoad?.()
      onReady?.()
    }
    const handleError = (event: ErrorEvent) => {
      onError?.(event)
    }
    script.addEventListener('load', handleLoad, { once: true })
    script.addEventListener('error', handleError, { once: true })
    document.head.appendChild(script)

    return () => {
      script.removeEventListener('load', handleLoad)
      script.removeEventListener('error', handleError)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- Script tag lifecycle tracks identity (`id`, `src`, and `inlineCode`).
  }, [id, inlineCode, src])

  return null
}
