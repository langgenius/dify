import type { ScriptHTMLAttributes } from 'react'
import { useEffect, useEffectEvent } from 'react'

type ScriptProps = Pick<
  ScriptHTMLAttributes<HTMLScriptElement>,
  'crossOrigin' | 'nonce' | 'type'
> & {
  onReady?: () => void
  onError?: (event: Event) => void
} & (
    | { id?: string; src: string; children?: never }
    | {
        id: string
        src?: never
        /** Inline code. */
        children: string
      }
  )

/** The listeners outlive the component, so a later mount knows a loaded script and retries a failed one. */
function createScript({ id, src, nonce, type, crossOrigin, children }: ScriptProps) {
  const script = document.createElement('script')
  if (id) script.id = id
  if (type) script.type = type
  if (nonce) script.nonce = nonce
  if (crossOrigin !== undefined) script.crossOrigin = crossOrigin
  if (src) {
    script.src = src
    script.async = true
    script.addEventListener('load', () => {
      script.dataset.loaded = 'true'
    })
    script.addEventListener('error', () => script.remove())
  } else if (children) {
    script.text = children
    script.dataset.loaded = 'true'
  }
  return script
}

/** Adds a script to `<head>` once per `id` or `src`, which React does not do for inline code. */
export function Script(props: ScriptProps) {
  const { id, src } = props
  const create = useEffectEvent(() => createScript(props))
  const handleReady = useEffectEvent(() => props.onReady?.())
  const handleError = useEffectEvent((event: Event) => props.onError?.(event))

  useEffect(() => {
    const selector = id ? `script#${CSS.escape(id)}` : `script[src="${CSS.escape(src ?? '')}"]`
    const existing = document.querySelector<HTMLScriptElement>(selector)
    const script = existing ?? create()
    const onLoad = () => handleReady()
    const onError = (event: Event) => handleError(event)
    script.addEventListener('load', onLoad)
    script.addEventListener('error', onError)
    if (!existing) document.head.appendChild(script)
    if (script.dataset.loaded === 'true') handleReady()
    return () => {
      script.removeEventListener('load', onLoad)
      script.removeEventListener('error', onError)
    }
  }, [id, src])

  return null
}
