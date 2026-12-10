import type { ComponentProps, ReactNode } from 'react'
import { cloneElement, isValidElement } from 'react'
import { useChatIsResponding } from '@/app/components/base/chat/chat/context'
import ThinkingDetails from './thinking-details'
import ThinkingElapsedLabel from './thinking-elapsed-label'
import { useLatchedCompletion } from './use-elapsed-timer'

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

  if (isValidElement<{ children?: ReactNode }>(children))
    return cloneElement(children, undefined, removeEndThink(children.props.children))

  return children
}

type ThinkBlockProps = ComponentProps<'details'> & {
  'data-think'?: boolean
  responseState?: 'active' | 'complete'
}

const ThinkDisclosure = ({
  children,
  responseState,
  className,
  open,
  ...rest
}: Omit<ThinkBlockProps, 'data-think'>) => {
  const isResponding = useChatIsResponding()
  const endThinkDetected = hasEndThink(children)
  const responseActive = responseState ? responseState === 'active' : isResponding === true
  // Stop when the marker arrives (normal completion) or the response is no longer
  // active (false = user stopped, undefined = historical conversation).
  const isComplete = useLatchedCompletion(endThinkDetected || !responseActive)
  const displayContent = endThinkDetected ? removeEndThink(children) : children

  return (
    <ThinkingDetails
      {...rest}
      data-think
      className={className}
      open={open}
      isComplete={isComplete}
      elapsedLabel={<ThinkingElapsedLabel isComplete={isComplete} />}
    >
      {displayContent}
    </ThinkingDetails>
  )
}

const ThinkBlock = ({ children, responseState, ...props }: ThinkBlockProps) => {
  const { 'data-think': isThink = false, ...rest } = props

  if (!isThink) return <details {...props}>{children}</details>

  return (
    <ThinkDisclosure {...rest} responseState={responseState}>
      {children}
    </ThinkDisclosure>
  )
}

export default ThinkBlock
