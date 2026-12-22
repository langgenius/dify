export const EditItemType = { Query: 'query', Answer: 'answer' } as const
export type EditItemType = (typeof EditItemType)[keyof typeof EditItemType]
