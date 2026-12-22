import type { MouseEvent, MouseEventHandler, ReactElement, ReactNode } from 'react'
import { cloneElement, isValidElement } from 'react'

export const SingleOptionTrigger = ({
  children,
  runSoleOption,
}: {
  children: ReactNode
  runSoleOption: () => void
}) => {
  const handleRunClick = (event?: MouseEvent<HTMLElement>) => {
    if (event?.defaultPrevented) return

    runSoleOption()
  }

  if (isValidElement(children)) {
    const childElement = children as ReactElement<{ onClick?: MouseEventHandler<HTMLElement> }>
    const originalOnClick = childElement.props?.onClick

    // oxlint-disable-next-line react/no-clone-element -- SingleOptionTrigger composes the child trigger's onClick handler without adding an extra wrapper button.
    return cloneElement(childElement, {
      onClick: (event: MouseEvent<HTMLElement>) => {
        if (typeof originalOnClick === 'function') originalOnClick(event)

        if (event?.defaultPrevented) return

        runSoleOption()
      },
    })
  }

  return (
    <button type="button" onClick={handleRunClick}>
      {children}
    </button>
  )
}
