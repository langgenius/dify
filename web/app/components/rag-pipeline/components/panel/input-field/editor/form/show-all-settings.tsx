import type { PipelineInputVarType } from '@/models/pipeline'
import { RiArrowRightSLine } from '@remixicon/react'
import { useSelector } from '@tanstack/react-form'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { withForm } from '@/app/components/base/form'
import { useHiddenFieldNames } from './hooks'

type ShowAllSettingsFormValues = Record<string, unknown> & {
  type?: PipelineInputVarType
}

const defaultFormValues: ShowAllSettingsFormValues = {}

type ShowAllSettingsProps = {
  handleShowAllSettings: () => void
}

const ShowAllSettings = withForm({
  defaultValues: defaultFormValues,
  props: {} as ShowAllSettingsProps,
  render: function Render({ form, handleShowAllSettings }) {
    const { t } = useTranslation(['appDebug'])
    const type = useSelector(form.store, (state) => state.values.type)

    const hiddenFieldNames = useHiddenFieldNames(type)

    return (
      <button
        type="button"
        className="flex w-full items-center gap-x-4 border-none bg-transparent p-0 text-start"
        onClick={handleShowAllSettings}
      >
        <div className="flex grow flex-col">
          <span className="flex min-h-6 items-center system-sm-medium text-text-secondary">
            {t(($) => $['variableConfig.showAllSettings'], { ns: 'appDebug' })}
          </span>
          <span className="pb-0.5 body-xs-regular text-text-tertiary first-letter:capitalize">
            {hiddenFieldNames}
          </span>
        </div>
        <RiArrowRightSLine className="size-4 shrink-0 text-text-secondary" aria-hidden="true" />
      </button>
    )
  },
})

export default ShowAllSettings
