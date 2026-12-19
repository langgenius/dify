from adapters.code_based_extension import ExtensionRegistry
from dify_app import DifyApp


def init_app(app: DifyApp):
    code_based_extension.init()


code_based_extension = ExtensionRegistry()
