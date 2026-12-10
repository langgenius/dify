'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient } from '@/app/components/workflow/nodes/human-input/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MemberList } from './member-list'

const i18nPrefix = 'nodes.humanInput'

type Props = {
  value: Recipient[]
  email: string
  onSelect: (value: string) => void
  list: AccountWithRoleResponse[]
}

const EMPTY_MEMBERS: AccountWithRoleResponse[] = []

const MemberSelector = ({ value, email, onSelect, list = EMPTY_MEMBERS }: Props) => {
  const { t } = useTranslation(['workflowHumanInput'])
  const [open, setOpen] = useState(false)
  const [searchValue, setSearchValue] = useState('')

  const handleSelect = useCallback(
    (memberId: string) => {
      onSelect(memberId)
      setOpen(false)
    },
    [onSelect],
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <Button
            className="w-full justify-between data-popup-open:bg-state-accent-hover"
            variant="ghost-accent"
          >
            <span aria-hidden="true" className="i-ri-contacts-book-line size-4" />
            <div>
              {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.trigger`], {
                ns: 'workflowHumanInput',
              })}
            </div>
          </Button>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        alignOffset={35}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <MemberList
          searchValue={searchValue}
          list={list}
          value={value}
          onSearchChange={setSearchValue}
          onSelect={handleSelect}
          email={email}
        />
      </PopoverContent>
    </Popover>
  )
}

export default MemberSelector
