type Props = {
  title: string
  subject?: string
  /** Puts the subject on the first line, for copy written to follow it. */
  subjectFirst?: boolean
}

export function ConsentHeading({ title, subject, subjectFirst = false }: Props) {
  const titleLine = <span className="block text-text-primary">{title}</span>
  const subjectLine = subject && (
    <span className="block wrap-break-word text-saas-dify-blue-inverted">{subject}</span>
  )
  return (
    <h1 className="title-4xl-semi-bold">
      {subjectFirst ? subjectLine : titleLine}
      {subjectFirst ? titleLine : subjectLine}
    </h1>
  )
}
