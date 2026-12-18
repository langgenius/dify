'use client'

import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Switch } from '@langgenius/dify-ui/switch'
import { memo, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'

type AutomaticIncludeWorkspaceMembersSectionProps = {
  checked?: boolean
  loading: boolean
  accessPolicyName?: string | null
  onChange?: (checked: boolean) => void
}

function AutomaticIncludeWorkspaceMembersSection({
  checked,
  loading,
  accessPolicyName,
  onChange,
}: AutomaticIncludeWorkspaceMembersSectionProps) {
  const { t } = useTranslation(['common', 'permission'])
  const labelId = useId()
  const descriptionId = useId()
  const [isConfirmOpen, setIsConfirmOpen] = useState(false)

  const handleCheckedChange = (nextChecked: boolean) => {
    if (nextChecked) {
      setIsConfirmOpen(true)
      return
    }

    onChange?.(false)
  }

  const handleConfirm = () => {
    setIsConfirmOpen(false)
    onChange?.(true)
  }

  return (
    <section className="flex min-h-21 items-center gap-4 rounded-xl border border-components-panel-border bg-background-default-subtle p-4">
      <div className="min-w-0 flex-1">
        <h2 id={labelId} className="system-sm-semibold text-text-secondary">
          {t(($) => $['accessRule.automaticallyIncludeWorkspaceMembers'], {
            ns: 'permission',
          })}
        </h2>
        <p id={descriptionId} className="mt-0.5 system-xs-regular text-text-tertiary">
          {t(($) => $['accessRule.automaticallyIncludeWorkspaceMembersDescription'], {
            ns: 'permission',
          })}
        </p>
      </div>
      <Switch
        size="lg"
        checked={checked ?? false}
        disabled={checked === undefined || !onChange}
        loading={loading}
        aria-labelledby={labelId}
        aria-describedby={descriptionId}
        onCheckedChange={handleCheckedChange}
      />
      <AlertDialog open={isConfirmOpen} onOpenChange={setIsConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {accessPolicyName
                ? t(
                    ($) =>
                      $['accessRule.automaticallyIncludeWorkspaceMembersConfirmTitleWithPolicy'],
                    { ns: 'permission', policyName: accessPolicyName },
                  )
                : t(($) => $['accessRule.automaticallyIncludeWorkspaceMembersConfirmTitle'], {
                    ns: 'permission',
                  })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t(($) => $['accessRule.automaticallyIncludeWorkspaceMembersConfirmDescription'], {
                ns: 'permission',
              })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton onClick={handleConfirm}>
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}

export default memo(AutomaticIncludeWorkspaceMembersSection)
