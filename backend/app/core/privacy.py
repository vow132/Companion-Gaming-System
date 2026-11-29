"""对其他用户展示的个人信息脱敏。"""


def mask_email(value: str | None) -> str | None:
    """``player@example.com`` → ``p***@example.com``；空值原样返回。

    订单、名额、聊天里内嵌的对方用户信息只需要昵称；完整邮箱是登录账号，
    暴露给交易对方会带来跳单（私下交易）和钓鱼风险。管理员在用户管理等
    后台接口里仍能看到完整邮箱。
    """
    if not value:
        return value
    local, sep, domain = value.partition("@")
    if not sep:
        return "***"
    return f"{local[:1]}***@{domain}"
