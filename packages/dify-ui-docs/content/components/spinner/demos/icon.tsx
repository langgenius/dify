import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import * as React from 'react'

export function SpinnerIconDemo() {
  const [loading, setLoading] = React.useState(false)

  React.useEffect(() => {
    if (!loading) return
    const timer = setTimeout(() => setLoading(false), 2000)
    return () => clearTimeout(timer)
  }, [loading])

  return (
    <IconButton
      aria-label={loading ? 'Loading voice preview' : 'Play voice preview'}
      aria-busy={loading || undefined}
      variant="secondary"
      size="lg"
      disabled={loading}
      focusableWhenDisabled
      onClick={() => setLoading(true)}
    >
      {loading ? (
        <SpinnerIcon />
      ) : (
        <span aria-hidden="true" className="i-ri-play-circle-line size-4" />
      )}
    </IconButton>
  )
}
