import type { ScriptHTMLAttributes } from 'react'
import { useEffect } from 'react'

export type ScriptProps = Omit<ScriptHTMLAttributes<HTMLScriptElement>, 'onLoad' | 'onError'> & {
  strategy?: 'beforeInteractive' | 'afterInteractive' | 'lazyOnload' | 'worker'
  onLoad?: () => void
  onReady?: () => void
  onError?: (error: unknown) => void
}

export default function Script({
  id,
  src,
  nonce,
  type,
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
  useEffect(() => {
    if (!src) {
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
    // eslint-disable-next-line react-hooks/exhaustive-deps -- External script tag lifecycle tracks identity (`id` and `src`).
  }, [id, src])

  if (src) return null

  return (
    <script
      id={id}
      nonce={nonce}
      type={type}
      dangerouslySetInnerHTML={dangerouslySetInnerHTML}
      {...rest}
    >
      {children}
    </script>
  )
}
