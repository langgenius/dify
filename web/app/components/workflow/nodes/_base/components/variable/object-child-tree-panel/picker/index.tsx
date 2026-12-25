import type { Field as FieldType, StructuredOutput } from '../../../../../llm/types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useId } from 'react'
import Field from './field'

type Props = {
  className?: string
  root: { nodeId?: string; nodeName?: string; attrName: string; attrAlias?: string }
  payload: StructuredOutput
  readonly?: boolean
  listboxId?: string
  optionIdPrefix?: string
  activeKey?: string
  isFieldDisabled?: (valueSelector: ValueSelector, field: FieldType) => boolean
  onHighlight?: (key: string) => void
  onSelect?: (valueSelector: ValueSelector, field?: FieldType) => void
}

export const PickerPanelMain = ({
  className,
  root,
  payload,
  readonly,
  listboxId,
  optionIdPrefix,
  activeKey,
  isFieldDisabled,
  onHighlight,
  onSelect,
}: Props) => {
  const headerId = useId()
  const schema = payload.schema
  const fieldNames = Object.keys(schema.properties)
  const fields = fieldNames.map((name) => (
    <Field
      key={name}
      name={name}
      payload={schema.properties[name]!}
      readonly={readonly}
      optionIdPrefix={optionIdPrefix}
      activeKey={activeKey}
      isFieldDisabled={isFieldDisabled}
      onHighlight={onHighlight}
      valueSelector={[root.nodeId!, root.attrName]}
      onSelect={onSelect}
    />
  ))

  return (
    <div className={cn(className)}>
      {/* Root info */}
      <div id={headerId} className="flex items-center justify-between px-2 py-1">
        <div className="flex">
          {root.nodeName && (
            <>
              <div className="max-w-25 truncate system-sm-medium text-text-tertiary">
                {root.nodeName}
              </div>
              <div className="system-sm-medium text-text-tertiary">.</div>
            </>
          )}
          <div className="system-sm-medium text-text-secondary">{root.attrName}</div>
        </div>
        <div
          className="ms-2 truncate system-xs-regular text-text-tertiary"
          title={root.attrAlias || 'object'}
        >
          {root.attrAlias || 'object'}
        </div>
      </div>
      {listboxId ? (
        <div id={listboxId} role="listbox" aria-labelledby={headerId}>
          {fields}
        </div>
      ) : (
        fields
      )}
    </div>
  )
}

const PickerPanel = ({ className, ...props }: Props) => {
  return (
    <div
      className={cn(
        'w-74 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg backdrop-blur-[5px]',
        className,
      )}
    >
      <PickerPanelMain {...props} />
    </div>
  )
}
export default memo(PickerPanel)
