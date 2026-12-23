import type { LabelProps } from '../label'
import { cn } from '@langgenius/dify-ui/cn'
import { noop } from 'es-toolkit/function'
import VarReferencePicker from '@/app/components/workflow/nodes/_base/components/variable/var-reference-picker'
import Label from '../label'

type VariableOrConstantInputFieldProps = {
  label: string
  labelOptions?: Omit<LabelProps, 'htmlFor' | 'label'>
  className?: string
}

const VariableOrConstantInputField = ({
  className,
  label,
  labelOptions,
}: VariableOrConstantInputFieldProps) => {
  return (
    <div className={cn('flex flex-col gap-y-0.5', className)}>
      <Label htmlFor="variable-or-constant" label={label} {...(labelOptions ?? {})} />
      <div className="flex items-center">
        <VarReferencePicker
          className="grow"
          nodeId=""
          readonly={false}
          value={[]}
          onChange={noop}
        />
      </div>
    </div>
  )
}

export default VariableOrConstantInputField
