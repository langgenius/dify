import { useEffect, useRef, useState } from 'react'
import { usePathname } from '@/next/navigation'

/**
 * Tells screen readers which page a navigation opened, because focus stays on the link. Pages set
 * their title at different times, some after loading data, so this follows the title itself.
 */
export function RouteAnnouncer() {
  const pathname = usePathname()
  const [firstPathname] = useState(pathname)
  const hasNavigatedRef = useRef(false)
  const titleRef = useRef('')
  const [announcement, setAnnouncement] = useState('')

  useEffect(() => {
    // Browsers read the title of the page they open themselves.
    if (pathname !== firstPathname) hasNavigatedRef.current = true
    const announceNewTitle = () => {
      if (document.title === titleRef.current) return
      titleRef.current = document.title
      if (hasNavigatedRef.current) setAnnouncement(document.title)
    }
    announceNewTitle()
    const observer = new MutationObserver(announceNewTitle)
    observer.observe(document.head, { childList: true, characterData: true, subtree: true })
    return () => observer.disconnect()
  }, [firstPathname, pathname])

  return (
    <div aria-live="polite" aria-atomic className="sr-only">
      {announcement}
    </div>
  )
}
