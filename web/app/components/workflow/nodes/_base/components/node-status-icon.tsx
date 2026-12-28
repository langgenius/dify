import { cn } from '@langgenius/dify-ui/cn'

type NodeStatusIconProps = {
  status: string
  className?: string
}
const NodeStatusIcon = ({ status, className }: NodeStatusIconProps) => {
  return (
    <>
      {status === 'succeeded' && (
        <span
          aria-hidden="true"
          className={cn('i-ri-checkbox-circle-fill size-4 shrink-0 text-text-success', className)}
        />
      )}
      {status === 'failed' && (
        <span
          aria-hidden="true"
          className={cn('i-ri-error-warning-line size-4 shrink-0 text-text-warning', className)}
        />
      )}
      {(status === 'stopped' || status === 'exception') && (
        <span
          aria-hidden="true"
          className={cn('i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary', className)}
        />
      )}
      {status === 'running' && (
        <span
          aria-hidden="true"
          className={cn(
            'i-ri-loader-2-line size-4 shrink-0 animate-spin text-text-accent',
            className,
          )}
        />
      )}
    </>
  )
}

export default NodeStatusIcon
