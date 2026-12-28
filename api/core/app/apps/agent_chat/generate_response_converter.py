from core.app.apps.chat.generate_response_converter import ChatAppGenerateResponseConverter


class AgentChatAppGenerateResponseConverter(ChatAppGenerateResponseConverter):
    """Agent chat shares the chat response envelope and visibility rules."""
