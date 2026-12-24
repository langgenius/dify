import type { TagResponse as Tag } from '@dify/contracts/api/console/tags/types.gen'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { TagSelector } from '@/features/tag-management/tag-selector'
import { consoleQuery } from '@/service/console'

type SkillCardTagsProps = {
  skillId: string
  skillName: string
  tags: string[]
  onOpenTagManagement?: () => void
}

export const SkillCardTags = ({
  skillId,
  skillName,
  tags,
  onOpenTagManagement = () => {},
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
    <TagSelector
      type="skill"
      targetId={skillId}
      contextLabel={skillName}
      value={selectedTags}
      canBindOrUnbindTags
      onOpenTagManagement={onOpenTagManagement}
    />
  )
}
