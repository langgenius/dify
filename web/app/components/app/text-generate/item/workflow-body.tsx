'use client'
import type { HumanInputFormSubmitData } from '@/app/components/base/chat/chat/answer/human-input-content/type'
import type { WorkflowProcess } from '@/app/components/base/chat/types'
import type { SiteInfo } from '@/models/share'
import { cn } from '@langgenius/dify-ui/cn'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useTranslation } from 'react-i18next'
import HumanInputFilledFormList from '@/app/components/base/chat/chat/answer/human-input-filled-form-list'
import HumanInputFormList from '@/app/components/base/chat/chat/answer/human-input-form-list'
import WorkflowProcessItem from '@/app/components/base/chat/chat/answer/workflow-process'
import ResultTab from './result-tab'
import { getGenerationTaskLabel } from './utils'

type WorkflowBodyProps = {
  content: unknown
  currentTab: string
  depth: number
  hideProcessDetail?: boolean
  isError: boolean
  humanInputFormDisabled?: boolean
  onSubmitHumanInputForm: (formToken: string, formData: HumanInputFormSubmitData) => Promise<void>
  onSwitchTab: (tab: string) => void
  showResultTabs: boolean
  siteInfo: SiteInfo | null
  taskId?: string
  workflowProcessData?: WorkflowProcess
}

const WorkflowBody = ({
  content,
  currentTab,
  depth,
  hideProcessDetail,
  isError,
  humanInputFormDisabled,
  onSubmitHumanInputForm,
  onSwitchTab,
  showResultTabs,
  siteInfo,
  taskId,
  workflowProcessData,
}: WorkflowBodyProps) => {
  const { t } = useTranslation(['runLog', 'share'])

  if (!workflowProcessData) return null

  const headerContent = (
    <>
      {taskId && (
        <div
          className={cn(
            'mb-2 flex items-center system-2xs-medium-uppercase text-text-accent-secondary',
            isError && 'text-text-destructive',
          )}
        >
          <span aria-hidden="true" className="me-1 i-ri-play-list-2-line size-3" />
          <span>{t(($) => $['generation.execution'], { ns: 'share' })}</span>
          <span className="px-1">·</span>
          <span>{getGenerationTaskLabel(taskId, depth)}</span>
        </div>
      )}
      {siteInfo && (
        <WorkflowProcessItem
          data={workflowProcessData}
          expand={workflowProcessData.expand}
          hideProcessDetail={hideProcessDetail}
          hideInfo={hideProcessDetail}
          readonly={!siteInfo.show_workflow_steps}
        />
      )}
    </>
  )

  const humanInputForms = (
    <>
      {workflowProcessData.humanInputFormDataList &&
        workflowProcessData.humanInputFormDataList.length > 0 && (
          <div className="px-4 pt-4">
            <HumanInputFormList
              humanInputFormDataList={workflowProcessData.humanInputFormDataList}
              disabled={humanInputFormDisabled}
              onHumanInputFormSubmit={onSubmitHumanInputForm}
            />
          </div>
        )}
      {workflowProcessData.humanInputFilledFormDataList &&
        workflowProcessData.humanInputFilledFormDataList.length > 0 && (
          <div className="px-4 pt-4">
            <HumanInputFilledFormList
              humanInputFilledFormDataList={workflowProcessData.humanInputFilledFormDataList}
            />
          </div>
        )}
    </>
  )

  if (!showResultTabs) {
    return (
      <>
        <div className="p-3">{headerContent}</div>
        {!isError && (
          <>
            {currentTab === 'RESULT' && humanInputForms}
            <ResultTab data={workflowProcessData} content={content} currentTab={currentTab} />
          </>
        )}
      </>
    )
  }

  return (
    <Tabs
      value={currentTab}
      onValueChange={(value) => {
        if (typeof value === 'string') onSwitchTab(value)
      }}
    >
      <div className="border-b border-divider-subtle p-3">
        {headerContent}
        <TabsList className="items-center gap-6 px-1">
          <TabsTab value="RESULT" className="py-3 system-sm-semibold-uppercase!">
            {t(($) => $.result, { ns: 'runLog' })}
          </TabsTab>
          <TabsTab value="DETAIL" className="py-3 system-sm-semibold-uppercase!">
            {t(($) => $.detail, { ns: 'runLog' })}
          </TabsTab>
          <TabsIndicator />
        </TabsList>
      </div>
      {!isError && (
        <>
          <TabsPanel value="RESULT">
            {humanInputForms}
            <ResultTab data={workflowProcessData} content={content} currentTab="RESULT" />
          </TabsPanel>
          <TabsPanel value="DETAIL">
            <ResultTab data={workflowProcessData} content={content} currentTab="DETAIL" />
          </TabsPanel>
        </>
      )}
    </Tabs>
  )
}

export default WorkflowBody
