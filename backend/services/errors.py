"""业务异常在 HTTP 入口统一转换为错误响应。"""


class ServiceError(Exception):
    """为业务失败提供稳定的错误码和供开发者排查的英文说明。"""

    def __init__(self, code: str, message: str):
        """保存业务错误码，并将英文详情传给标准异常基类。"""
        super().__init__(message)
        self.code = code


class Unauthorized(ServiceError):
    """表示缺少有效会话或登录凭据有误。"""


class Forbidden(ServiceError):
    """表示已认证用户没有执行当前操作的权限。"""


class NotFound(ServiceError):
    """表示目标资源不存在或对当前用户不可见。"""


class Conflict(ServiceError):
    """表示操作与当前数据状态或唯一性约束冲突。"""
