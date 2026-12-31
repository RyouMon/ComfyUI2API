"""Shared failure types for validating workflow inputs."""


class WorkflowError(ValueError):
    """The input cannot be represented by the selected workflow."""


class MediaInputError(WorkflowError):
    """An input is invalid, unavailable or outside the task directory."""


class ConfigurationConflict(ValueError):
    """A guarded update was based on a different persisted revision."""


class ComfyUIError(RuntimeError):
    def __init__(self, message: str, code: str = "COMFYUI_ERROR"):
        super().__init__(message)
        self.code = code


class TelaError(RuntimeError):
    def __init__(self, message: str, code: str = "TELA_ERROR"):
        super().__init__(message)
        self.code = code


class LLMError(RuntimeError):
    def __init__(self, message: str, code: str = "LLM_ERROR"):
        super().__init__(message)
        self.code = code
