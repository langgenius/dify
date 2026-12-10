type Props = {
  title: string
  subject?: string
}

export function ConsentHeading({ title, subject }: Props) {
  return (
    <h1 className="title-4xl-semi-bold">
      <span className="block text-text-primary">{title}</span>
      {subject && (
        <span className="block wrap-break-word text-saas-dify-blue-inverted">{subject}</span>
      )}
    </h1>
  )
}
