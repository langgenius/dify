import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore } from '../store/workflow'
import { formatWorkflowRunIdentifier } from '../utils/common'

const RunningTitle = () => {
  const { t } = useTranslation(['workflow'] as const)
  const isChatflow = useAtomValue(isChatflowAtom)
  const historyWorkflowData = useStore((s) => s.historyWorkflowData)

  return (
    <div className="flex h-4.5 items-center text-xs text-text-tertiary">
      <span
        aria-hidden
        className="me-1 i-custom-vender-line-time-clock-play size-3 text-text-tertiary"
      />
      <span>
        {isChatflow
          ? `Test Chat${formatWorkflowRunIdentifier(historyWorkflowData?.finished_at, historyWorkflowData?.status)}`
          : `Test Run${formatWorkflowRunIdentifier(historyWorkflowData?.finished_at, historyWorkflowData?.status)}`}
      </span>
      <span className="mx-1">·</span>
      <span className="ms-1 flex h-4.5 items-center rounded-[5px] border border-util-colors-indigo-indigo-300 bg-components-badge-bg-dimm px-1 text-2xs font-semibold text-util-colors-indigo-indigo-600 uppercase">
        {t(($) => $['common.viewOnly'], { ns: 'workflow' })}
      </span>
    </div>
  )
}

export default memo(RunningTitle)
