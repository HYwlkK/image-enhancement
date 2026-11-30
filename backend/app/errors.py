class AppError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def not_found():
    return AppError(404, "RESOURCE_NOT_FOUND", "资源不存在、已过期或不属于当前会话，请重新上传。")
