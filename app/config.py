"""
配置管理 —— 所有敏感信息从环境变量读取，绝不写死在代码里。

为什么这么做？
--------------
一个常见的错误做法（Q7）：把第三方 LLM 的 API Key 和数据库密码**明文硬编码在源码常量里**。
后果是：任何能读到源码的人（包括离职人员、代码托管平台）都能拿到并盗用这些凭证。

这里的做法：
    - 敏感配置全部走环境变量（生产环境由部署平台注入）
    - 代码里只留占位默认值，且默认值必须是"明显不可用"的
    - .env 文件加入 .gitignore，绝不提交到版本库
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """项目配置。

    BaseSettings 会自动从环境变量读取同名字段（不区分大小写）。
    比如定义了 database_url，就会去找 DATABASE_URL 这个环境变量。
    """

    model_config = SettingsConfigDict(
        env_file=".env",  # 本地开发时从 .env 读
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 数据库连接串。默认值故意指向本地开发库，生产环境必须由环境变量覆盖
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/ivdref"

    # JWT 签名密钥。生产环境必须换成足够长的随机串
    jwt_secret: str = "dev-only-change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 8

    # 外部 AI 服务密钥。默认留空——没配就不允许调用，而不是偷偷用别人的
    llm_api_key: str = ""
    llm_base_url: str = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    llm_model: str = "glm-4v-flash"

    debug: bool = False


@lru_cache
def get_settings() -> Settings:
    """获取配置单例。

    lru_cache 让这个函数只执行一次，之后都返回缓存结果——
    避免每次请求都重新解析环境变量。
    """
    return Settings()


settings = get_settings()
