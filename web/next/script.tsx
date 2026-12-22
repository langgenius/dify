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
  if (typeof dangerouslySetInnerHTML?.__html === 'string') return dangerouslySetInnerHTML.__html
  if (typeof children === 'string') return children
  if (Array.isArray(children) && children.every((item) => typeof item === 'string'))
    return children.join('')
  return undefined
}

function applyDataAttributes(script: HTMLScriptElement, attrs: Record<string, unknown>) {
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith('data-') && value !== undefined && value !== null) {
      script.setAttribute(key, String(value))
    }
  }
}

function attachScriptEvents(
  script: HTMLScriptElement,
  onLoaded: () => void,
  onError?: (error: unknown) => void,
) {
  const handleError = (event: ErrorEvent) => onError?.(event)
  script.addEventListener('load', onLoaded, { once: true })
  script.addEventListener('error', handleError, { once: true })
  return () => {
    script.removeEventListener('load', onLoaded)
    script.removeEventListener('error', handleError)
  }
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
    const notifyReady = () => {
      onLoad?.()
      onReady?.()
    }

    if (!src) {
      if (!inlineCode) {
        notifyReady()
        return
      }

      const alreadyExecuted = id
        ? Boolean(document.querySelector<HTMLScriptElement>(`script#${CSS.escape(id)}`))
        : executedInlineRef.current === inlineCode
      if (alreadyExecuted) {
        notifyReady()
        return
      }

      const script = document.createElement('script')
      if (id) script.id = id
      if (type) script.type = type
      if (nonce) script.nonce = nonce
      applyDataAttributes(script, rest)
      script.dataset.loaded = 'true'
      script.text = inlineCode
      executedInlineRef.current = inlineCode
      document.head.appendChild(script)
      notifyReady()
      return
    }

    const selector = id ? `script#${CSS.escape(id)}` : `script[src="${CSS.escape(src)}"]`
    const existing = document.querySelector<HTMLScriptElement>(selector)
    if (existing) {
      if (existing.dataset.loaded === 'true') {
        notifyReady()
        return
      }
      return attachScriptEvents(existing, notifyReady, onError)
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
    applyDataAttributes(script, rest)

    // These outlive this component, so a later mount knows a loaded script and retries a failed one.
    script.addEventListener('load', () => {
      script.dataset.loaded = 'true'
    })
    script.addEventListener('error', () => script.remove())
    const detach = attachScriptEvents(script, notifyReady, onError)
    document.head.appendChild(script)
    return detach
    // eslint-disable-next-line react-hooks/exhaustive-deps -- Script tag lifecycle tracks identity (`id`, `src`, and `inlineCode`).
  }, [id, inlineCode, src])

  return null
}
