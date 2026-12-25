import type { VariablePayload } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { capitalize } from 'es-toolkit/string'
import { memo } from 'react'
import { isConversationVar, isENV, isGlobalVar, isRagVariableVar } from '../../var-prefix'
import { useVarColor } from '../hooks'
import VariableIcon from './variable-icon'
import VariableName from './variable-name'
import VariableNodeLabel from './variable-node-label'

const VariableLabel = ({
  nodeType,
  nodeTitle,
  variables,
  variableType,
  className,
  errorMsg,
  warningMsg,
  onClick,
  isExceptionVariable,
  ref,
  notShowFullPath,
  rightSlot,
}: VariablePayload) => {
  const varColorClassName = useVarColor(variables, isExceptionVariable)
  const message = errorMsg || warningMsg
  const isShowNodeLabel = !(
    isENV(variables) ||
    isConversationVar(variables) ||
    isGlobalVar(variables) ||
    isRagVariableVar(variables)
  )

  const badgeClassName = cn(
    'inline-flex h-6 max-w-full items-center space-x-0.5 rounded-md border-[0.5px] border-components-panel-border-subtle bg-components-badge-white-to-dark px-1.5 shadow-xs',
    onClick &&
      'cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
    className,
  )
  const badgeChildren = (
    <>
      {isShowNodeLabel && <VariableNodeLabel nodeType={nodeType} nodeTitle={nodeTitle} />}
      {notShowFullPath && (
        <>
          <span className="i-ri-more-line size-3 shrink-0 text-text-secondary" />
          <span className="shrink-0 system-xs-regular text-divider-deep">/</span>
        </>
      )}
      <VariableIcon variables={variables} className={varColorClassName} />
      <VariableName
        variables={variables}
        className={cn(varColorClassName)}
        notShowFullPath={notShowFullPath}
      />
      {!!variableType && (
        <span className="shrink-0 system-xs-regular text-text-tertiary">
          {capitalize(variableType)}
        </span>
      )}
      {!!message && (
        <span
          aria-hidden
          className="i-custom-vender-line-alertsAndFeedback-warning size-3 shrink-0 text-text-warning"
        />
      )}
      {rightSlot}
    </>
  )
  const badge = onClick ? (
    <span
      role="button"
      tabIndex={0}
      className={badgeClassName}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget) return
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          e.currentTarget.dispatchEvent(
            new MouseEvent('click', {
              bubbles: true,
              cancelable: true,
              ctrlKey: e.ctrlKey,
              metaKey: e.metaKey,
            }),
          )
        }
      }}
      ref={ref}
      {...(isExceptionVariable ? { 'data-testid': 'exception-variable' } : {})}
    >
      {badgeChildren}
    </span>
  ) : (
    <span
      className={badgeClassName}
      ref={ref}
      {...(isExceptionVariable ? { 'data-testid': 'exception-variable' } : {})}
    >
      {badgeChildren}
    </span>
  )

  if (!message) return badge

  return (
    <Tooltip>
      <TooltipTrigger render={badge} />
      <TooltipContent>{message}</TooltipContent>
    </Tooltip>
  )
}

export default memo(VariableLabel)
