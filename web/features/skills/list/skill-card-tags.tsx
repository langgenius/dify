import type { TagResponse as Tag } from '@dify/contracts/api/console/tags/types.gen'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { TagSelector } from '@/features/tag-management/tag-selector'
import { consoleQuery } from '@/service/console'

type SkillCardTagsProps = {
  skillId: string
  tags: string[]
  onOpenTagManagement?: () => void
}

const noop = () => {}

export const SkillCardTags = ({
  skillId,
  tags,
  onOpenTagManagement = noop,
}: SkillCardTagsProps) => {
  const { data: tagList = [] } = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: {
        query: {
          type: 'skill',
        },
      },
    }),
  )
  const selectedTags = useMemo<Tag[]>(() => {
    const selectedTagNames = new Set(tags)
    return tagList.filter((tag) => tag.type === 'skill' && selectedTagNames.has(tag.name))
  }, [tagList, tags])

  return (
    <div className="group/tag-area relative w-full min-w-0 overflow-hidden">
      <TagSelector
        type="skill"
        targetId={skillId}
        value={selectedTags}
        canBindOrUnbindTags
        className="focus-visible:-outline-offset-2"
        onOpenTagManagement={onOpenTagManagement}
      />
    </div>
  )
}
