import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import copy from 'copy-to-clipboard'
import { useState } from 'react'

export function useTokenClipboard() {
  const [copied, setCopied] = useState(false)
  const [failed, setFailed] = useState(false)
  const resetTimeout = useTimeout()
  const reset = () => {
    resetTimeout.clear()
    setCopied(false)
    setFailed(false)
  }
  const copySecret = async (secret: string) => {
    reset()
    try {
      const succeeded = await copy(secret)
      setCopied(succeeded)
      setFailed(!succeeded)
      if (succeeded) resetTimeout.start(1500, () => setCopied(false))
    } catch {
      setFailed(true)
    }
  }
  return { copied, failed, reset, copySecret }
}
