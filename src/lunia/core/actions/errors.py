class CapabilityError(RuntimeError):
    """目标执行器不支持该行动。"""


class ActionRejectedError(RuntimeError):
    """平台返回了行动失败响应。"""
