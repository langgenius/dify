export async function writeTextToClipboard(text: string): Promise<void> {
  if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Fall through to the legacy path when browsers deny Clipboard API access.
    }
  }

  return fallbackCopyTextToClipboard(text)
}

async function fallbackCopyTextToClipboard(text: string): Promise<void> {
  const previousActiveElement = document.activeElement
  const textArea = document.createElement('textarea')
  textArea.value = text
  textArea.style.position = 'fixed' // Avoid scrolling to bottom
  document.body.appendChild(textArea)
  textArea.focus()
  textArea.select()
  try {
    // oxlint-disable-next-line typescript/no-deprecated -- Fallback for non-secure HTTP contexts or denied Clipboard API where no modern replacement exists.
    const successful = document.execCommand('copy')
    if (successful) return Promise.resolve()

    return Promise.reject(new Error('document.execCommand failed'))
  } catch (err) {
    return Promise.reject(convertAnyToError(err))
  } finally {
    document.body.removeChild(textArea)
    if (previousActiveElement instanceof HTMLElement && previousActiveElement.isConnected)
      previousActiveElement.focus({ preventScroll: true })
  }
}

function convertAnyToError(err: unknown): Error {
  if (err instanceof Error) return err

  return new Error(`Caught: ${String(err)}`)
}
