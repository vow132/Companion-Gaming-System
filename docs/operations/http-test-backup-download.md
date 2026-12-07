# 纯 HTTP 测试环境下载备份

生产环境保持 `BACKEND_DEBUG=false`，使用 HTTPS。备份下载 Cookie 为 HttpOnly、SameSite 且 Secure。

仅在明确的隔离开发/测试环境中，将 `BACKEND_DEBUG=true` 后重启后端，可使用局域网纯 HTTP 页面下载备份。使用 HTTPS 或收到 HTTPS 转发头时，即使 DEBUG 开启也会使用 Secure Cookie。

该兼容设置不取消管理员岗位、密码二次验证、设备会话、令牌版本及数据库一次性消费校验。测试结束后恢复生产配置。
