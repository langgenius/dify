import type { ComponentProps, ReactNode } from 'react'
import { isValidElement } from 'react'
import { useChatIsResponding } from '@/app/components/base/chat/chat/context'
import ThinkingDetails from './thinking-details'
import { useElapsedTimer } from './use-elapsed-timer'

const hasEndThink = (children: ReactNode): boolean => {
  if (typeof children === 'string') return children.includes('[ENDTHINKFLAG]')

  if (Array.isArray(children)) return children.some((child) => hasEndThink(child))

  if (isValidElement<{ children?: ReactNode }>(children))
    return hasEndThink(children.props.children)

  return false
}

const removeEndThink = (children: ReactNode): ReactNode => {
  if (typeof children === 'string') return children.replace('[ENDTHINKFLAG]', '')

  if (Array.isArray(children)) return children.map((child) => removeEndThink(child))

  if (isValidElement<{ children?: ReactNode }>(children)) {
    const { type: Component, props, key } = children
    return (
      <Component key={key ?? undefined} {...props}>
        {removeEndThink(props.children)}
      </Component>
    )
  }

  return children
}

const useThinkTimer = (children: ReactNode, responseState?: 'active' | 'complete') => {
  const isResponding = useChatIsResponding()
  const endThinkDetected = hasEndThink(children)
  const responseActive = responseState ? responseState === 'active' : isResponding === true
  // Stop when the marker arrives (normal completion) or the response is no longer
  // active (false = user stopped, undefined = historical conversation).
  return useElapsedTimer(endThinkDetected || !responseActive)
}

type ThinkBlockProps = ComponentProps<'details'> & {
  'data-think'?: boolean
  responseState?: 'active' | 'complete'
}

const ThinkBlock = ({ children, responseState, ...props }: ThinkBlockProps) => {
  const { elapsedTime, hasStarted, isComplete } = useThinkTimer(children, responseState)
  const displayContent = removeEndThink(children)
  const { 'data-think': isThink = false, className, open, ...rest } = props

  if (!isThink) return <details {...props}>{children}</details>

  return (
    <ThinkingDetails
      {...rest}
      data-think={isThink}
      className={className}
      open={open}
      isComplete={isComplete}
      elapsedTime={hasStarted ? elapsedTime : undefined}
    >
      {displayContent}
    </ThinkingDetails>
  )
}

export default ThinkBlock
