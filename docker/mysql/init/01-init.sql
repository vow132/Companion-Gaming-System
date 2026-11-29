-- 官方 mysql 镜像会根据 MYSQL_DATABASE / MYSQL_USER / MYSQL_PASSWORD 自动建库、
-- 建用户并授权（utf8mb4 由 compose 的启动参数指定）。这里不再写死库名和用户名，
-- 否则改了 .env 里的名字，初始化脚本会因为授权给不存在的用户而失败。
SELECT 'Database initialized by the official entrypoint' AS message;
