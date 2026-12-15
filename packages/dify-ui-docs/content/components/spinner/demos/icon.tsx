import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import * as React from 'react'

export function SpinnerIconDemo() {
  const [loading, setLoading] = React.useState(false)
  const loadingTimeout = useTimeout()

  return (
    <IconButton
      aria-label={loading ? 'Loading voice preview' : 'Play voice preview'}
      aria-busy={loading || undefined}
      variant="secondary"
      size="lg"
      disabled={loading}
      focusableWhenDisabled
      onClick={() => {
        setLoading(true)
        loadingTimeout.start(2000, () => setLoading(false))
      }}
    >
      {loading ? (
        <SpinnerIcon />
      ) : (
        <span aria-hidden="true" className="i-ri-play-circle-line size-4" />
      )}
    </IconButton>
  )
}
