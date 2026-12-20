'use client'
import { memo } from 'react'
import EmbeddedChatbot from '@/app/components/base/chat/embedded-chatbot'
import AuthenticatedLayout from '../../_components/authenticated-layout'

const Chatbot = () => {
  return (
    <AuthenticatedLayout>
      <EmbeddedChatbot />
    </AuthenticatedLayout>
  )
}

export default memo(Chatbot)
