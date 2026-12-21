import type { RecipientData, Recipient as RecipientItem } from '../../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Switch } from '@langgenius/dify-ui/switch'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { currentWorkspaceAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import EmailInput from './email-input'
import MemberSelector from './member-selector'

const i18nPrefix = 'nodes.humanInput'

type Props = {
  data: RecipientData
  onChange: (data: RecipientData) => void
}

const Recipient = ({ data, onChange }: Props) => {
  const { t } = useTranslation(['workflowHumanInput'])
  const wholeWorkspaceId = useId()
  const titleId = useId()
  const { data: userProfileEmail } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.email,
  })
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const { data: members } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const accounts = members?.accounts || []

  const handleMemberSelect = (id: string) => {
    onChange(
      produce(data, (draft) => {
        draft.items.push({
          type: 'member',
          user_id: id,
        })
      }),
    )
  }

  const handleEmailAdd = (email: string) => {
    onChange(
      produce(data, (draft) => {
        draft.items.push({
          type: 'external',
          email,
        })
      }),
    )
  }

  const handleDelete = (recipients: RecipientItem[]) => {
    onChange(
      produce(data, (draft) => {
        draft.items = draft.items.filter(
          (item) =>
            !recipients.some((recipient) =>
              recipient.type === 'member'
                ? item.user_id === recipient.user_id
                : item.email === recipient.email,
            ),
        )
      }),
    )
  }

  return (
    <div className="space-y-1">
      <div className="rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs">
        <div className="flex h-10 items-center justify-between ps-3 pe-1">
          <div className="flex grow items-center gap-2">
            <span aria-hidden="true" className="i-ri-group-line size-4 text-text-secondary" />
            <div id={titleId} className="system-sm-medium text-text-secondary">
              {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.title`], {
                ns: 'workflowHumanInput',
              })}
            </div>
          </div>
          <div className="w-21.5">
            <MemberSelector
              value={data.items}
              email={userProfileEmail}
              list={accounts}
              labelId={titleId}
              onSelect={handleMemberSelect}
            />
          </div>
        </div>
        <EmailInput
          email={userProfileEmail}
          value={data.items}
          list={accounts}
          labelId={titleId}
          onDelete={handleDelete}
          onSelect={handleMemberSelect}
          onAdd={handleEmailAdd}
        />
      </div>
      <div className="flex h-10 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg ps-2.5 pe-3 shadow-xs">
        <div className="flex h-5 w-5 items-center justify-center rounded-xl bg-components-icon-bg-blue-solid text-[14px]">
          <span className="bg-linear-to-r from-components-avatar-shape-fill-stop-0 to-components-avatar-shape-fill-stop-100 bg-clip-text font-semibold text-shadow-shadow-1 uppercase opacity-90">
            {currentWorkspace?.name[0]?.toLocaleUpperCase()}
          </span>
        </div>
        <label
          htmlFor={wholeWorkspaceId}
          className={cn('grow cursor-pointer system-sm-medium text-text-secondary')}
        >
          {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.allMembers`], {
            workspaceName: currentWorkspace.name.replace(/'/g, '’'),
            ns: 'workflowHumanInput',
          })}
        </label>
        <Switch
          id={wholeWorkspaceId}
          checked={data.whole_workspace}
          onCheckedChange={(checked) => onChange({ ...data, whole_workspace: checked })}
        />
      </div>
    </div>
  )
}

export default memo(Recipient)
