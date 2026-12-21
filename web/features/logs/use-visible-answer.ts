import { useCallback, useState } from 'react'

export function useVisibleAnswer() {
  // A long conversation may have many runs. Only read activity for answers near the viewport.
  const [visible, setVisible] = useState(false)
  const observe = useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true)
          observer.disconnect()
        }
      },
      { rootMargin: '200px' },
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return { visible, observe }
}
