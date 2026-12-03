import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import * as React from 'react'

export function SpinnerIconDemo() {
  const [loading, setLoading] = React.useState(false)

  return (
    <IconButton
      aria-label="Play voice preview"
      variant="secondary"
      size="lg"
      disabled={loading}
      focusableWhenDisabled
      onClick={() => {
        setLoading(true)
        setTimeout(() => setLoading(false), 2000)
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
